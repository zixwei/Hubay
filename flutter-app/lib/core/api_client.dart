import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:dio/dio.dart';
import 'package:dio/io.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'auth_store.dart';
import 'badge_refresh.dart';
import 'billing_purchase.dart';
import 'config.dart';
import 'errors.dart';
import 'models.dart';
import 'time_format.dart';
import 'l10n.dart';
import 'app_log.dart';

part 'api_client_models.dart';
part 'api_client_core.dart';
part 'api_client_agents.dart';
part 'api_client_account.dart';
part 'api_client_tasks.dart';
part 'api_client_memories.dart';
part 'api_client_fleet.dart';
part 'api_client_groups.dart';
part 'api_client_skills.dart';
part 'api_client_helpers.dart';

final Provider<ApiClient> apiClientProvider = Provider<ApiClient>(
  (ref) => ApiClient(authStore: ref.watch(authStoreProvider)),
);

/// Thin-client gate self-report (#x892lb P7): the cloud Hub refuses
/// sync writes from clients below these floors with 426. Keep
/// [kOctopusClientVersion] in sync with pubspec.yaml `version`
/// (0.1.90+90 at introduction); bump both together.
const String kOctopusClientVersion = '0.1.110';
const String kOctopusSyncProtocol = '2';

/// 对 Dio 的统一封装: 自动附加租户密钥、超时控制、错误映射。
/// 实现按域拆在 api_client_*.dart part 文件 (core 抽象类 +
/// 域 mixin, move-only); 本类只留构造转发与公开静态常量,
/// 公开 API 与子类 override 语义不变。
class ApiClient extends _ApiClientCore
    with
        _ApiAgents,
        _ApiAccount,
        _ApiTasks,
        _ApiMemories,
        _ApiFleet,
        _ApiGroups,
        _ApiSkills {
  ApiClient({
    required AuthStore authStore,
    Dio? dio,
    List<Duration> retryDelays = defaultRetryDelays,
  }) : super(authStore: authStore, dio: dio, retryDelays: retryDelays);

  /// 远程模式经 Tailscale Funnel 跨境中继, 连接偶发被掐/超时
  /// (2026-12-15 真机 Agents 页红字"请求超时")。Hub 本身响应
  /// <1s, 失败几乎都是链路抖动, 自动重试即可自愈, 不该让用户
  /// 手动点重试。退避两档, 共 3 次尝试。
  static const List<Duration> defaultRetryDelays = <Duration>[
    Duration(milliseconds: 800),
    Duration(seconds: 2),
  ];

  /// B4-R3: bootstrap 是探针, 不是必经之路。单次尝试不重试,
  /// connect/send/receive 全压到短超时; Hub 不可达时探针快速
  /// 失败, 调用方逐区回退单端点, 不被重试链 (退避+长超时) 拖住。
  static const Duration bootstrapProbeTimeout = Duration(seconds: 5);

  /// 连接码有效期 (分钟): Hub 上限 60。旧版不传 ttl 落到 Hub
  /// 默认 15 分钟且界面不提示, 主人复制指令包后 agent 晚兑换
  /// 就吃 401; 现在明传 60, 界面按 expires_at 显示到期。
  static const int connectCodeTtlMinutes = 60;
}
