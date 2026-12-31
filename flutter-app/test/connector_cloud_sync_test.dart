import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/api_client.dart';
import 'package:octopus/core/auth_store.dart';
import 'package:octopus/core/connector_cloud_sync.dart';
import 'package:octopus/core/errors.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/core/third_party_connectors.dart';

part 'connector_cloud_sync_test_support.dart';
part 'connector_cloud_sync_test_basic.dart';
part 'connector_cloud_sync_test_r3.dart';
part 'connector_cloud_sync_test_r4.dart';
part 'connector_cloud_sync_test_r5_r6.dart';

void main() {
  _registerCloudSyncBasicTests();
  _registerCloudSyncR3Tests();
  _registerCloudSyncR4Tests();
  _registerCloudSyncR5R6Tests();
}
