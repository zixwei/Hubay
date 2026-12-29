import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/widgets/fleet_board_pane.dart';

Map<String, dynamic> sixFieldJson() => <String, dynamic>{
      'task_id': 'T1',
      'title': '修 Deploy',
      'status': 'in_review',
      'instruction': <String, dynamic>{
        'text': '修 Skillpedia Deploy, 按 #98 口径',
        'kind': 'relay',
        'source': 'muse',
      },
      'instruction_version': 2,
      'deliverables': <String>['PR CI green'],
      'acceptance_criteria': <Map<String, dynamic>>[
        <String, dynamic>{'text': 'Deploy success', 'check': 'check-runs'},
      ],
      'non_goals': <Map<String, dynamic>>[
        <String, dynamic>{'text': '不放松 audit', 'judge': 'diff 无阈值变更'},
      ],
      'change_log': <Map<String, dynamic>>[
        <String, dynamic>{
          'change': 'initial',
          'impact': 'new card',
          'at': '2026-12-29T00:00:00Z',
          'by': 'muse',
          'instruction_version': 2,
        },
      ],
      'conclusion': <String, dynamic>{
        'instruction_version': 2,
        'head': 'abc123',
        'verdict': 'accepted',
        'by': 'wuse',
        'stale': false,
      },
    };

void main() {
  test('model parses six fields from task_view shape', () {
    final FleetTask t = FleetTask.fromJson(sixFieldJson());
    expect(t.hasSixField, isTrue);
    expect(t.isLegacyCard, isFalse);
    expect(t.isPartialSixField, isFalse);
    expect(t.instructionKind, 'relay');
    expect(t.instructionSource, 'muse');
    expect(t.instructionVersion, 2);
    expect(t.deliverables, <String>['PR CI green']);
    expect(t.conclusionBy, 'wuse');
    expect(t.conclusionVersion, 2);
  });

  test('legacy and partial cards are told apart, bad shapes empty', () {
    final FleetTask legacy = FleetTask.fromJson(
        <String, dynamic>{'task_id': 'T2', 'status': 'open'});
    expect(legacy.isLegacyCard, isTrue);
    final FleetTask partial = FleetTask.fromJson(<String, dynamic>{
      'task_id': 'T3',
      'status': 'open',
      'instruction': <String, dynamic>{
        'text': 'x',
        'kind': 'relay',
        'source': 'muse',
      },
      'deliverables': <dynamic>[1, '  '],
      'acceptance_criteria': 'bad',
    });
    expect(partial.isPartialSixField, isTrue);
    expect(partial.deliverables, isEmpty);
    expect(partial.acceptanceCriteria, isEmpty);
  });

  testWidgets('section shows all six fields, relay not owner words',
      (WidgetTester tester) async {
    final FleetTask t = FleetTask.fromJson(sixFieldJson());
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: FleetCardTemplateSection(task: t)),
    ));
    expect(find.textContaining('修 Skillpedia Deploy'), findsOneWidget);
    expect(find.textContaining('转述自 muse'), findsOneWidget);
    expect(find.textContaining('PR CI green'), findsOneWidget);
    expect(find.textContaining('Deploy success'), findsOneWidget);
    expect(find.textContaining('不放松 audit'), findsOneWidget);
    expect(find.textContaining('initial'), findsOneWidget);
    expect(find.textContaining('accepted'), findsOneWidget);
    expect(find.textContaining('wuse'), findsOneWidget);
    expect(find.textContaining('muse'), findsWidgets);
  });

  test('malformed entries and bad instruction source are partial', () {
    Map<String, dynamic> variant(void Function(Map<String, dynamic>) edit) {
      final Map<String, dynamic> j = sixFieldJson();
      edit(j);
      return j;
    }

    final List<Map<String, dynamic>> bad = <Map<String, dynamic>>[
      variant((Map<String, dynamic> j) =>
          j['acceptance_criteria'] = <Map<String, dynamic>>[
            <String, dynamic>{}
          ]),
      variant((Map<String, dynamic> j) =>
          j['acceptance_criteria'] = <Map<String, dynamic>>[
            <String, dynamic>{'text': 'x'}
          ]),
      variant((Map<String, dynamic> j) =>
          j['non_goals'] = <Map<String, dynamic>>[
            <String, dynamic>{'text': 'x', 'judge': '  '}
          ]),
      variant((Map<String, dynamic> j) => j['instruction'] =
          <String, dynamic>{'text': 'x', 'kind': 'original', 'source': 'muse'}),
      variant((Map<String, dynamic> j) => j['instruction'] =
          <String, dynamic>{'text': 'x', 'kind': 'relay', 'source': ''}),
      variant((Map<String, dynamic> j) => j['instruction'] =
          <String, dynamic>{'text': 'x', 'kind': 'weird', 'source': 'muse'}),
    ];
    for (final Map<String, dynamic> j in bad) {
      final FleetTask t = FleetTask.fromJson(j);
      expect(t.hasSixField, isFalse);
      expect(t.isPartialSixField, isTrue);
    }
    final FleetTask wiped = FleetTask.fromJson(<String, dynamic>{
      'task_id': 'T4',
      'status': 'open',
      'instruction_version': 3,
    });
    expect(wiped.isLegacyCard, isFalse);
    expect(wiped.isPartialSixField, isTrue);
  });

  test('mixed bad entries are partial, not silently filtered (#519 B1)', () {
    Map<String, dynamic> variant(void Function(Map<String, dynamic>) edit) {
      final Map<String, dynamic> j = sixFieldJson();
      edit(j);
      return j;
    }

    final List<Map<String, dynamic>> bad = <Map<String, dynamic>>[
      // deliverables 好条目混坏条目: 非字符串 / 空白 / null
      variant((Map<String, dynamic> j) =>
          j['deliverables'] = <dynamic>['PR CI green', 42]),
      variant((Map<String, dynamic> j) =>
          j['deliverables'] = <dynamic>['PR CI green', '  ']),
      variant((Map<String, dynamic> j) =>
          j['deliverables'] = <dynamic>['PR CI green', null]),
      variant((Map<String, dynamic> j) => j['deliverables'] = 'PR CI green'),
      // acceptance/non_goals/change_log 好条目混非对象条目
      variant((Map<String, dynamic> j) => j['acceptance_criteria'] =
          <dynamic>[...(j['acceptance_criteria'] as List<dynamic>), 'bad']),
      variant((Map<String, dynamic> j) => j['non_goals'] =
          <dynamic>[...(j['non_goals'] as List<dynamic>), 7]),
      variant((Map<String, dynamic> j) => j['change_log'] =
          <dynamic>[...(j['change_log'] as List<dynamic>), null]),
      variant((Map<String, dynamic> j) => j['acceptance_criteria'] = 'bad'),
      // instruction 非对象 / 字段非字符串
      variant((Map<String, dynamic> j) => j['instruction'] = '修 Deploy'),
      variant((Map<String, dynamic> j) => j['instruction'] =
          <String, dynamic>{'text': 'x', 'kind': 1, 'source': 'muse'}),
    ];
    for (final Map<String, dynamic> j in bad) {
      final FleetTask t = FleetTask.fromJson(j);
      expect(t.sixFieldMalformed, isTrue);
      expect(t.hasSixField, isFalse);
      expect(t.isLegacyCard, isFalse);
      expect(t.isPartialSixField, isTrue);
    }
    // 基线: 全好仍完整, 字段缺席仍旧卡
    expect(FleetTask.fromJson(sixFieldJson()).hasSixField, isTrue);
    expect(
        FleetTask.fromJson(<String, dynamic>{'task_id': 'T2'}).isLegacyCard,
        isTrue);
  });

  test('empty text with kind/source is partial, not legacy (#519 B2)', () {
    for (final Map<String, dynamic> instruction in <Map<String, dynamic>>[
      <String, dynamic>{'text': '', 'kind': 'relay', 'source': 'muse'},
      <String, dynamic>{'kind': 'original', 'source': ''},
      <String, dynamic>{'text': '  ', 'source': 'muse'},
    ]) {
      final FleetTask t = FleetTask.fromJson(<String, dynamic>{
        'task_id': 'T5',
        'status': 'open',
        'instruction': instruction,
      });
      expect(t.isLegacyCard, isFalse);
      expect(t.isPartialSixField, isTrue);
    }
  });

  testWidgets('legacy card says no six fields', (WidgetTester tester) async {
    final FleetTask t = FleetTask.fromJson(
        <String, dynamic>{'task_id': 'T2', 'status': 'open'});
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: FleetCardTemplateSection(task: t)),
    ));
    expect(find.textContaining('旧卡'), findsOneWidget);
  });
}
