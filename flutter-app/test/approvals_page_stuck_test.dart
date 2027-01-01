// 2026-12-19 真机: 权限页整页转圈后报网络失败, 列表出来后点
// 批准确认无反应。根因: /agents 经 Funnel 22-41s, 串行阻塞已
// 到手的审批渲染; 批准无进行中状态且成功只靠 SSE 刷新。
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/api_client.dart';
import 'package:octopus/core/auth_store.dart';
import 'package:octopus/core/errors.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/pages/approvals_page.dart';
import 'package:octopus/pages/tasks_page.dart';
part 'approvals_page_stuck_test_support.dart';
part 'approvals_page_stuck_test_basic.dart';
part 'approvals_page_stuck_test_inbox.dart';
part 'approvals_page_stuck_test_fleet.dart';

void main() {
  _registerApprovalsBasicTests();
  _registerApprovalsInboxTests();
  _registerApprovalsFleetTests();
}
