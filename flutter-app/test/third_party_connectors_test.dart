import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/connectable_agents.dart';
import 'package:octopus/core/third_party_connectors.dart';
import 'package:octopus/pages/third_party_connectors_section.dart';

part 'third_party_connectors_test_catalog.dart';
part 'third_party_connectors_test_official.dart';
part 'third_party_connectors_test_batches.dart';
part 'third_party_connectors_test_matrix.dart';
part 'third_party_connectors_test_official_part1.dart';
part 'third_party_connectors_test_official_part2.dart';
part 'third_party_connectors_test_official_part3.dart';
part 'third_party_connectors_test_official_part4.dart';
part 'third_party_connectors_test_matrix_part1.dart';
part 'third_party_connectors_test_matrix_part2.dart';
part 'third_party_connectors_test_matrix_part3.dart';
part 'third_party_connectors_test_matrix_part4.dart';
part 'third_party_connectors_test_catalog_part1.dart';
part 'third_party_connectors_test_catalog_part2.dart';
part 'third_party_connectors_test_catalog_part3.dart';
part 'third_party_connectors_test_batches_part1.dart';
part 'third_party_connectors_test_batches_part2.dart';
part 'third_party_connectors_test_batches_part3.dart';

class _MemorySecretStore implements SecretStore {
  final Map<String, String> values = <String, String>{};

  @override
  Future<String?> read(String key) async => values[key];

  @override
  Future<void> write(String key, String value) async {
    values[key] = value;
  }

  @override
  Future<void> delete(String key) async {
    values.remove(key);
  }

  @override
  Future<List<String>> keys() async => values.keys.toList();
}


/// 官方校验的假 HTTP 层: 按 host+path 脚本化响应, 记录请求
/// (方法/地址/头), 断言校验打的是官方端点且密钥只进该进的地方。
class _ScriptedAdapter implements HttpClientAdapter {
  _ScriptedAdapter(this.routes);

  /// key = host + path, value = (状态码, 响应体); 体可以是
  /// Map/List/String, 测 200 身份未确认的各种形状。
  final Map<String, (int, Object?)> routes;
  final List<RequestOptions> requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    final (int, Object?) route =
        routes['${options.uri.host}${options.uri.path}'] ??
        (404, <String, Object?>{});
    final Object? body = route.$2;
    return ResponseBody.fromString(
      body is String ? body : jsonEncode(body),
      route.$1,
      headers: <String, List<String>>{
        Headers.contentTypeHeader: <String>[
          body is String ? 'text/html' : Headers.jsonContentType,
        ],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}
ThirdPartyVerifiedAccount _v(
  String? label, [
  List<String> identities = const <String>[],
]) => ThirdPartyVerifiedAccount(label: label, identities: identities);


/// 记录请求并按脚本回 JSON 的假适配器 (校验官方接口形状, 不联网)。
class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this.responder);

  final ({int status, Object? body}) Function(RequestOptions options)
      responder;
  final List<RequestOptions> requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    final ({int status, Object? body}) r = responder(options);
    return ResponseBody.fromString(
      jsonEncode(r.body),
      r.status,
      headers: <String, List<String>>{
        Headers.contentTypeHeader: <String>[Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

Dio _scriptedDio(_ScriptedAdapter adapter) {
  return Dio(
    BaseOptions(validateStatus: (int? status) => status != null),
  )..httpClientAdapter = adapter;
}

/// 原始响应体假适配器 (XML / 重复键 / 深嵌套 JSON 等真实解码
/// 路径探针用, 不联网)。
class _RawAdapter implements HttpClientAdapter {
  _RawAdapter(this.responder);

  final ({int status, String body, String contentType}) Function(
    RequestOptions options,
  ) responder;
  final List<RequestOptions> requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    final ({int status, String body, String contentType}) r =
        responder(options);
    return ResponseBody.fromString(
      r.body,
      r.status,
      headers: <String, List<String>>{
        Headers.contentTypeHeader: <String>[r.contentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

Dio _dioWith(HttpClientAdapter adapter) =>
    Dio(BaseOptions(validateStatus: (int? status) => status != null))
      ..httpClientAdapter = adapter;

void main() {
  _registerCatalogGroups();
  _registerOfficialGroups();
  _registerBatchGroups();
  _registerMatrixGroups();
}

class _FakeAdapter implements HttpClientAdapter {
  _FakeAdapter(this.body, {this.status = 200});

  final Object body;
  final int status;
  RequestOptions? last;

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    last = options;
    return ResponseBody.fromString(
      jsonEncode(body),
      status,
      headers: <String, List<String>>{
        Headers.contentTypeHeader: <String>[Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}
