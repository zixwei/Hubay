import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/errors.dart';
import 'package:octopus/core/fleet_board_views.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/widgets/fleet_board_pane.dart';

part 'fleet_board_views_test_part1.dart';
part 'fleet_board_views_test_part2.dart';

final DateTime kNow = DateTime.utc(2026, 12, 22, 12);

Map<String, dynamic> taskJson(
  String id,
  String status, {
  Map<String, dynamic> extra = const <String, dynamic>{},
}) =>
    <String, dynamic>{
      'task_id': id,
      'title': '卡 $id',
      'status': status,
      ...extra,
    };

Map<String, dynamic> boardJson({
  List<Map<String, dynamic>> tasks = const <Map<String, dynamic>>[],
  List<String> claimable = const <String>[],
  List<Map<String, dynamic>> questions = const <Map<String, dynamic>>[],
  int namedOpen = 0,
  int? namedOldest,
  List<Map<String, dynamic>> core = const <Map<String, dynamic>>[],
  List<Map<String, dynamic>> others = const <Map<String, dynamic>>[],
  List<Map<String, dynamic>> heartbeats = const <Map<String, dynamic>>[],
}) =>
    <String, dynamic>{
      'tasks': tasks,
      'heartbeats': heartbeats,
      'action_cards': <dynamic>[],
      'in_review': <String>[
        for (final Map<String, dynamic> t in tasks)
          if (t['status'] == 'in_review') t['task_id'] as String,
      ],
      'pending_handoff': <String>[
        for (final Map<String, dynamic> t in tasks)
          if (t['status'] == 'pending_handoff') t['task_id'] as String,
      ],
      'claimable': claimable,
      'questions': questions,
      'named_acks_open': namedOpen,
      'named_acks_oldest_open_seconds': namedOldest,
      'presence': <String, dynamic>{'core': core, 'others': others},
    };

Map<String, dynamic> questionJson({
  String id = 'Q1',
  Object? resolver = 'user',
  Object? resolution,
  bool reversible = true,
  Map<String, dynamic> extra = const <String, dynamic>{},
}) =>
    <String, dynamic>{
      'question_id': id,
      'text': '选哪个方案?',
      'options': <String, String>{'a': '方案甲', 'b': '方案乙'},
      'recommendation': 'a',
      'resolver': resolver,
      'reversible': reversible,
      'resolution': resolution,
      ...extra,
    };

Widget wrapPane(
  FleetBoard board, {
  FleetBoardView? initialView,
  bool loaded = true,
  Set<String> staleFields = const <String>{},
  Set<String> retainedFields = const <String>{},
  Set<String> resolvingIds = const <String>{},
  bool resolveUnsupported = false,
  void Function(FleetQuestion, String)? onResolve,
  VoidCallback? onOpenNamedAcks,
}) =>
    MaterialApp(
      home: Scaffold(
        body: FleetBoardPane(
          board: board,
          loaded: loaded,
          now: kNow,
          staleFields: staleFields,
          retainedFields: retainedFields,
          initialView: initialView,
          resolvingIds: resolvingIds,
          resolveUnsupported: resolveUnsupported,
          onResolve: onResolve,
          onOpenNamedAcks: onOpenNamedAcks,
        ),
      ),
    );

void main() {
  _registerFleetBoardViewsTestPart1();
  _registerFleetBoardViewsTestPart2();
}
