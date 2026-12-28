/// 全局静态配置: Hub 地址、轮询间隔、超时时间。
class AppConfig {
  AppConfig._();

  /// Hub 默认地址 (内嵌 Hub)。
  static const String defaultHubUrl = 'http://127.0.0.1:8000';

  /// 云端 Hub 现行地址 (2026-12-28 GCP -> AWS Lightsail 搬家)。
  static const String cloudHubUrl = 'https://3-137-217-92.sslip.io';

  /// 已退役的云端 Hub 地址: 存量桌面配置命中即自动迁移到
  /// [cloudHubUrl], 用户不用改设置、不用重填密钥。只认精确
  /// origin (scheme+host+端口, 忽略大小写/尾斜杠/默认端口),
  /// 自托管自定义地址与 loopback 一律不动。
  static const Set<String> legacyCloudHubOrigins = <String>{
    'https://136-109-163-28.sslip.io',
    'https://octopus-hub.tail0ac420.ts.net',
  };

  /// 存量地址迁移: 命中退役云端 origin 返回 [cloudHubUrl],
  /// 其余原样返回 (含 null/空/自定义/loopback)。
  static String? migrateLegacyHubUrl(String? url) {
    if (url == null) return null;
    final String trimmed = url.trim();
    if (trimmed.isEmpty) return url;
    final Uri? uri = Uri.tryParse(trimmed);
    if (uri == null || uri.host.isEmpty) return url;
    final String scheme = uri.scheme.toLowerCase();
    final bool defaultPort = !uri.hasPort ||
        (scheme == 'https' && uri.port == 443) ||
        (scheme == 'http' && uri.port == 80);
    final String origin = defaultPort
        ? '$scheme://${uri.host.toLowerCase()}'
        : '$scheme://${uri.host.toLowerCase()}:${uri.port}';
    final bool bareOrigin = uri.path.isEmpty || uri.path == '/';
    if (bareOrigin && legacyCloudHubOrigins.contains(origin)) {
      return cloudHubUrl;
    }
    return url;
  }

  /// SSE 断开超过该时长仍未恢复, 才启用轮询回退 (回退只是兜底,
  /// 正常情况页面只靠 SSE 事件刷新, 不轮询)。
  static const Duration eventStreamFallbackAfter = Duration(seconds: 30);

  /// 连接超时。远程模式经 Tailscale Funnel 跨境建连 (TLS+中继),
  /// 5 秒不够, 真机给 guse 建成员时误报超时 (2026-12-15)。
  static const Duration connectTimeout = Duration(seconds: 20);

  /// 响应(接收)超时。远程 Hub 同上, 放宽到 30 秒。
  static const Duration receiveTimeout = Duration(seconds: 30);
}
