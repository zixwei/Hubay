part of 'third_party_connectors.dart';

Future<ThirdPartyVerifiedIdentity> verifyThirdPartyKey(
  ThirdPartyConnectorDef def,
  String key, {
  Dio? dio,
}) async {
  final Dio client =
      dio ??
      Dio(
        BaseOptions(
          connectTimeout: AppConfig.connectTimeout,
          receiveTimeout: AppConfig.receiveTimeout,
          // 状态码自己判, 避免 Dio 异常里带响应体往上冒。
          validateStatus: (int? status) => status != null,
        ),
      );
  try {
    switch (def.id) {
      case 'github':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.github.com/user',
          options: Options(
            headers: <String, String>{
              'Authorization': 'Bearer $key',
              'Accept': 'application/vnd.github+json',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(githubAccountLabel(resp.data));
      case 'gmail':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://gmail.googleapis.com/gmail/v1/users/me/profile',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        if (resp.statusCode == 401 || resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('Google 拒绝了这个令牌, 访问令牌可能已过期, 请重新获取后粘贴'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(gmailAccountLabel(resp.data));
      case 'notion':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.notion.com/v1/users/me',
          options: Options(
            headers: <String, String>{
              'Authorization': 'Bearer $key',
              'Notion-Version': '2022-06-28',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(notionAccountLabel(resp.data));
      case 'slack':
        final Response<dynamic> resp = await client.post<dynamic>(
          'https://slack.com/api/auth.test',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        // Slack 令牌无效也回 HTTP 200 + ok:false, 必须自己判。
        if (resp.data is! Map || (resp.data as Map)['ok'] != true) {
          throw ThirdPartyConnectException(tr('Slack 拒绝了这个令牌, 请确认令牌没填错、没过期'));
        }
        final String? slackLabel =
            cleanThirdPartyLabel(slackAccountLabel(resp.data));
        final String? slackStable = slackStableId(resp.data);
        // ok:true 但认不出任何身份 (label 与 stable 皆空,
        // 含零宽-only 字段净化后为空): 不落盘, 防重连
        // 追加无身份重复条目 (wuse #317 m3)。任一在场
        // 即放行, 官方响应必带 ids, 合法路径零误拦。
        if (slackLabel == null && slackStable == null) {
          throw ThirdPartyConnectException(
            tr('Slack 校验失败: 没确认到账号身份, 请确认令牌没填错后重试'),
          );
        }
        return ThirdPartyVerifiedIdentity(
          label: slackLabel,
          stableId: slackStable,
        );
      case 'google-workspace':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://www.googleapis.com/oauth2/v3/userinfo',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        if (resp.statusCode == 401 || resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('Google 拒绝了这个令牌, 访问令牌可能已过期, 请重新获取后粘贴'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(googleAccountLabel(resp.data));
      case 'discord':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://discord.com/api/v10/users/@me',
          options: Options(
            headers: <String, String>{
              'Authorization': discordAuthorization(key),
              // Discord 官方要求带 User-Agent, 否则可能被拦。
              'User-Agent':
                  'DiscordBot (https://github.com/zixwei/Hubay, 1.0)',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireIdentity(
          def,
          discordAccountLabel(resp.data),
          discordStableId(resp.data),
        );
      case 'postgresql':
        try {
          return _labelIdentity(await probePostgres(key));
        } on DataPayProbeException catch (e) {
          throw dataPayProbeFailure(def, e.error);
        }
      case 'mongodb':
        try {
          return _labelIdentity(await probeMongo(key));
        } on DataPayProbeException catch (e) {
          throw dataPayProbeFailure(def, e.error);
        }
      case 'supabase':
        if (!key.startsWith('sbp_')) {
          throw ThirdPartyConnectException(
            tr('这是项目 anon/service_role 密钥, 不是 Personal Access Token (sbp_ 开头)'),
          );
        }
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.supabase.com/v1/projects',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(supabaseAccountLabel(resp.data));
      case 'firebase':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://firebase.googleapis.com/v1beta1/projects',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        if (resp.statusCode == 401 || resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('Google 拒绝了这个令牌, 访问令牌可能已过期, 请重新获取后粘贴'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(firebaseAccountLabel(resp.data));
      case 'stripe':
        if (key.startsWith('pk_')) {
          throw ThirdPartyConnectException(
            tr('这是 pk_ 公开密钥, 校验不了账号; 请用 rk_ 受限密钥'),
          );
        }
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.stripe.com/v1/account',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(stripeAccountLabel(resp.data));
      case 'shopify':
        final ({String domain, String token})? credential =
            parseShopifyCredential(key);
        if (credential == null) {
          throw ThirdPartyConnectException(
            tr('格式不对: 请按「店铺域名|令牌」粘贴, 域名须是 *.myshopify.com'),
          );
        }
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://${credential.domain}/admin/api/2024-10/shop.json',
          options: Options(
            headers: <String, String>{
              'X-Shopify-Access-Token': credential.token,
            },
          ),
        );
        if (resp.statusCode == 404) {
          throw ThirdPartyConnectException(tr('找不到这个店铺, 请确认店铺域名没填错'));
        }
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(shopifyAccountLabel(resp.data, credential.domain));
      case 'paypal':
        final ({String environment, String clientId, String secret})?
        credential = parsePayPalCredential(key);
        if (credential == null) {
          throw ThirdPartyConnectException(
            tr('格式不对: 请按「live|Client ID|Secret」粘贴, 环境写 live 或 sandbox'),
          );
        }
        final String host = credential.environment == 'live'
            ? 'api-m.paypal.com'
            : 'api-m.sandbox.paypal.com';
        final String basic = base64Encode(
          utf8.encode('${credential.clientId}:${credential.secret}'),
        );
        final Response<dynamic> resp = await client.post<dynamic>(
          'https://$host/v1/oauth2/token',
          data: <String, String>{'grant_type': 'client_credentials'},
          options: Options(
            contentType: Headers.formUrlEncodedContentType,
            headers: <String, String>{'Authorization': 'Basic $basic'},
          ),
        );
        if (resp.statusCode == 401 || resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('PayPal 拒绝了这组凭据, 请确认 Client ID、Secret 与环境 (live/sandbox) 对得上'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        if (resp.data is! Map ||
            (resp.data as Map)['access_token'] is! String) {
          throw ThirdPartyConnectException(tr('PayPal 校验失败, 请稍后重试'));
        }
        return _labelIdentity(paypalAccountLabel(resp.data, credential.environment));

      case 'youtube':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://www.googleapis.com/youtube/v3/channels',
          queryParameters: <String, String>{
            'part': 'snippet',
            'mine': 'true',
          },
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        if (resp.statusCode == 401 || resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('Google 拒绝了这个令牌, 访问令牌可能已过期, 请重新获取后粘贴'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return youtubeVerifiedAccount(resp.data);
      case 'dropbox':
        final Response<dynamic> resp = await client.post<dynamic>(
          'https://api.dropboxapi.com/2/users/get_current_account',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          dropboxAccountLabel(resp.data),
          dropboxStableId(resp.data),
        );
      case 'airtable':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.airtable.com/v0/meta/whoami',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          airtableAccountLabel(resp.data),
          airtableStableId(resp.data),
        );
      case 'jira':
        final ({String site, String email, String token})? parts =
            jiraCredentialParts(key);
        if (parts == null) {
          throw ThirdPartyConnectException(
            tr('Jira 格式不对: 请按 站点|邮箱|API 令牌 粘贴, 如 your-site.atlassian.net|you@example.com|令牌'),
          );
        }
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://${parts.site}/rest/api/3/myself',
          options: Options(
            headers: <String, String>{
              'Authorization':
                  'Basic ${base64Encode(utf8.encode('${parts.email}:${parts.token}'))}',
              'Accept': 'application/json',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        final String? label = jiraAccountLabel(resp.data);
        // 无身份不得用手填站点兜底落盘。
        return _requireStableIdentity(
          def,
          label == null ? null : '$label · ${parts.site}',
          jiraStableId(resp.data, parts.site),
        );
      case 'telegram':
        // 官方 Bot API 形式: token 在 URL 路径里 (见函数头注释)。
        // 先验格式, 避免把任意字符串拼进路径。
        _requireCleanToken(
          key,
          tr('Telegram Bot Token 格式不对, 请粘贴 @BotFather 给的完整令牌'),
        );
        if (!RegExp(r'^\d+:[A-Za-z0-9_-]+$').hasMatch(key)) {
          throw ThirdPartyConnectException(
            tr('Telegram Bot Token 格式不对, 请粘贴 @BotFather 给的完整令牌'),
          );
        }
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.telegram.org/bot$key/getMe',
        );
        if (resp.statusCode == 401 || resp.statusCode == 404) {
          throw ThirdPartyConnectException(
            tr('Telegram 拒绝了这个令牌, 请确认令牌没填错、没被 @BotFather 重置'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        if (resp.data is! Map || (resp.data as Map)['ok'] != true) {
          throw ThirdPartyConnectException(
            tr('Telegram 拒绝了这个令牌, 请确认令牌没填错、没被 @BotFather 重置'),
          );
        }
        return _requireIdentity(
          def,
          telegramAccountLabel(resp.data),
          telegramStableId(resp.data),
        );
      case 'whatsapp':
        final ({String phoneNumberId, String accessToken})? credential =
            parseWhatsAppCredential(key);
        if (credential == null) {
          throw ThirdPartyConnectException(
            tr('WhatsApp 请按 phone_number_id:access_token 格式粘贴 (Meta 官方 Cloud API)'),
          );
        }
        // Meta Graph API 版本钉 v26.0 (2026 年官方示例版);
        // Graph 版本约两年退役, 到期前升版。
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://graph.facebook.com/v26.0/${credential.phoneNumberId}',
          queryParameters: <String, String>{
            'fields': 'id,display_phone_number,verified_name',
          },
          options: Options(
            headers: <String, String>{
              'Authorization': 'Bearer ${credential.accessToken}',
            },
          ),
        );
        if (resp.statusCode == 400) {
          // Graph code 190 = 令牌无效/过期, 指向令牌本身 (M5)。
          final Object? err =
              resp.data is Map ? (resp.data as Map)['error'] : null;
          final Object? errCode = err is Map ? err['code'] : null;
          // code 190 认 int/double/字符串形态 (含带空白),
          // 规范化层一处归一, 不枚举 (wuse #317 m6)。
          final bool tokenInvalid = (errCode is num && errCode == 190) ||
              (errCode is String && num.tryParse(errCode.trim()) == 190);
          if (tokenInvalid) {
            throw ThirdPartyConnectException(
              tr('WhatsApp 令牌无效或已过期, 请重新获取访问令牌后粘贴'),
            );
          }
          throw ThirdPartyConnectException(
            tr('WhatsApp 校验失败, 请确认 Phone Number ID 是这个令牌能访问的号码, 且令牌带 whatsapp_business_messaging / whatsapp_business_management 权限'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return _requireIdentity(
          def,
          whatsappAccountLabel(
            resp.data,
            expectedPhoneNumberId: credential.phoneNumberId,
          ),
          whatsappStableId(
            resp.data,
            expectedPhoneNumberId: credential.phoneNumberId,
          ),
        );
      case 'zoom':
        final String token = normalizeBearerToken(key);
        _requireCleanToken(token, tr('Zoom 访问令牌格式不对, 请重新粘贴完整令牌'));
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.zoom.us/v2/users/me',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $token'},
          ),
        );
        if (resp.statusCode == 401) {
          throw ThirdPartyConnectException(
            tr('Zoom 拒绝了这个令牌, 访问令牌约 1 小时过期, 请重新获取后粘贴'),
          );
        }
        if (resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('Zoom 令牌缺少读用户权限, Server-to-Server 应用需 user:read:admin, 用户级 OAuth 需 user:read:user'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return _requireIdentity(
          def,
          zoomAccountLabel(resp.data),
          zoomStableId(resp.data),
        );
      case 'microsoft-365':
        return await _verifyMicrosoftGraph(client, def, key);
      case 'outlook':
        // 除 /me 外再探收件箱文件夹; 该探针最低权限
        // Mail.ReadBasic, 只证明到这一级, 不宣称能读正文 (B3)。
        // 只取文件夹 id/名, 不读邮件内容。
        return await _verifyMicrosoftGraph(
          client,
          def,
          key,
          probePath: '/me/mailFolders/inbox',
          scopeHint: 'Mail.ReadBasic',
        );
      case 'microsoft-teams':
        // 除 /me 外再探已加入团队, 证明令牌真带 Team.ReadBasic.All。
        return await _verifyMicrosoftGraph(
          client,
          def,
          key,
          probePath: '/me/joinedTeams',
          scopeHint: 'Team.ReadBasic.All',
        );
      case 'linear':
        // Linear 个人 API Key 官方要求 Authorization 头直接放密钥,
        // 不加 Bearer 前缀 (Bearer 是 OAuth 令牌的写法)。
        final Response<dynamic> resp = await client.post<dynamic>(
          'https://api.linear.app/graphql',
          data: <String, String>{
            'query': '{ viewer { id name email } }',
          },
          options: Options(
            headers: <String, String>{
              'Authorization': key,
              'Content-Type': 'application/json',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        // GraphQL 失败也可能回 HTTP 200 + errors, 必须自己判:
        // viewer.id 解析不到即拒绝。
        return _requireStableIdentity(
          def,
          linearAccountLabel(resp.data),
          linearStableId(resp.data),
        );
      case 'asana':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://app.asana.com/api/1.0/users/me',
          queryParameters: <String, String>{'opt_fields': 'gid,name,email'},
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          asanaAccountLabel(resp.data),
          asanaStableId(resp.data),
        );
      case 'trello':
        final ({String apiKey, String token})? parts =
            trelloCredentialParts(key);
        if (parts == null) {
          throw ThirdPartyConnectException(
            tr('Trello 格式不对: 请按 API Key|Token 粘贴'),
          );
        }
        // Trello 官方 REST API 只认 key/token 查询参数 (无请求头
        // 写法); 只发给 api.trello.com, 报错不透传请求细节。
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.trello.com/1/members/me',
          queryParameters: <String, String>{
            'key': parts.apiKey,
            'token': parts.token,
            'fields': 'id,username,fullName',
          },
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          trelloAccountLabel(resp.data),
          trelloStableId(resp.data),
        );
      case 'gitlab':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://gitlab.com/api/v4/user',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          gitlabAccountLabel(resp.data),
          gitlabStableId(resp.data),
        );
      case 'figma':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.figma.com/v1/me',
          options: Options(
            headers: <String, String>{'X-Figma-Token': key},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          figmaAccountLabel(resp.data),
          figmaStableId(resp.data),
        );
      case 'salesforce':
        final Map<String, String> bundle = parseCredentialBundle(
          def,
          key,
          <String>['instance_url', 'access_token'],
        );
        final String base =
            salesforceInstanceBase(def, bundle['instance_url']!);
        final Response<dynamic> resp = await client.get<dynamic>(
          '$base/services/oauth2/userinfo',
          options: Options(
            headers: <String, String>{
              'Authorization': 'Bearer ${bundle['access_token']}',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          salesforceAccountLabel(resp.data),
          salesforceStableId(resp.data),
        );
      case 'hubspot':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.hubapi.com/account-info/v3/details',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        if (resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('HubSpot 拒绝了这个令牌, 请确认 private app 勾上了 account-info 读取权限'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          hubspotAccountLabel(resp.data),
          hubspotStableId(resp.data),
        );
      case 'vercel':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.vercel.com/v2/user',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          vercelAccountLabel(resp.data),
          vercelStableId(resp.data),
        );
      case 'sentry':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://sentry.io/api/0/organizations/',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          sentryAccountLabel(resp.data),
          sentryStableId(resp.data),
        );
      case 'gcp':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://cloudresourcemanager.googleapis.com/v1/projects',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        if (resp.statusCode == 401 || resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('Google Cloud 拒绝了这个令牌, 访问令牌可能已过期, 请重新获取后粘贴'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        // 无可见项目: 令牌可能有效, 但没有服务器确认的身份可
        // 区分账号, 拒绝保存, 绝不合成共享的「无可见项目」条目。
        final Object? gcpData = resp.data;
        if (gcpData is Map &&
            gcpData['projects'] is List &&
            (gcpData['projects'] as List).isEmpty) {
          throw ThirdPartyConnectException(
            tr('Google Cloud 令牌没有可见项目, 无法区分账号, 本次没有保存; 请换一个能看到项目的令牌'),
          );
        }
        return _requireStableIdentity(
          def,
          gcpAccountLabel(resp.data),
          gcpStableId(resp.data),
        );
      case 'aws':
        final Map<String, String> bundle = parseCredentialBundle(
          def,
          key,
          <String>['access_key_id', 'secret_access_key'],
        );
        final String region =
            (bundle['region'] ?? '').isEmpty ? 'us-east-1' : bundle['region']!;
        if (!RegExp(r'^[a-z]{2}(-gov)?-[a-z]+-\d$').hasMatch(region)) {
          throw ThirdPartyConnectException(
            tr('AWS region 格式不对, 如 us-east-1'),
          );
        }
        final String host = awsStsHost(region);
        const String body = 'Action=GetCallerIdentity&Version=2011-06-15';
        final DateTime nowUtc = DateTime.now().toUtc();
        final String? sessionToken = bundle['session_token'];
        final Response<dynamic> resp = await client.post<dynamic>(
          'https://$host/',
          data: body,
          options: Options(
            headers: <String, String>{
              'Content-Type': 'application/x-www-form-urlencoded',
              'X-Amz-Date': _awsAmzDate(nowUtc),
              if (sessionToken != null && sessionToken.isNotEmpty)
                'X-Amz-Security-Token': sessionToken,
              'Authorization': awsSigV4Authorization(
                accessKeyId: bundle['access_key_id']!,
                secretAccessKey: bundle['secret_access_key']!,
                sessionToken: sessionToken,
                region: region,
                host: host,
                body: body,
                nowUtc: nowUtc,
              ),
            },
            responseType: ResponseType.plain,
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          awsAccountLabel(resp.data),
          awsStableId(resp.data),
        );
      case 'azure':
        final Map<String, String> bundle = parseCredentialBundle(
          def,
          key,
          <String>[
            'tenant_id',
            'client_id',
            'client_secret',
            'subscription_id',
          ],
        );
        final String tenant = bundle['tenant_id']!;
        final Response<dynamic> tokenResp = await client.post<dynamic>(
          azureTokenUrl(tenant),
          data: <String, String>{
            'grant_type': 'client_credentials',
            'client_id': bundle['client_id']!,
            'client_secret': bundle['client_secret']!,
            'scope': 'https://management.azure.com/.default',
          },
          options: Options(
            contentType: Headers.formUrlEncodedContentType,
          ),
        );
        _throwForStatus(def, tokenResp.statusCode);
        final Object? tokenData = tokenResp.data;
        final Object? accessToken =
            tokenData is Map ? tokenData['access_token'] : null;
        if (accessToken is! String ||
            accessToken.isEmpty ||
            hasBadCredentialChars(accessToken)) {
          throw ThirdPartyConnectException(
            tr('Azure 没有返回访问令牌, 请确认服务主体配置'),
          );
        }
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://management.azure.com/subscriptions/'
          '${Uri.encodeComponent(bundle['subscription_id']!)}'
          '?api-version=2022-12-01',
          options: Options(
            headers: <String, String>{
              'Authorization': 'Bearer $accessToken',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          azureAccountLabel(resp.data),
          azureStableId(
            resp.data,
            bundleTenantId: bundle['tenant_id'],
            bundleSubscriptionId: bundle['subscription_id'],
          ),
        );
      case 'runway':
        // 官方 organization 响应无稳定账号 id, 剩余额度不能当
        // 身份, 开放连接前不校验不保存 (目录已降即将支持,
        // 这里兜底, 不发任何请求)。
        throw ThirdPartyConnectException(
          tr('Runway 官方接口没有稳定账号标识, 暂未开放连接'),
        );
      case 'elevenlabs':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.elevenlabs.io/v1/user',
          options: Options(
            headers: <String, String>{'xi-api-key': key},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          elevenLabsAccountLabel(resp.data),
          elevenLabsStableId(resp.data),
        );
      case 'kling':
        final ({String accessKey, String secretKey})? credential =
            parseKlingCredential(key);
        if (credential == null) {
          throw ThirdPartyConnectException(
            tr('Kling 要填 AccessKey:SecretKey, 中间一个英文冒号'),
          );
        }
        final String jwt = klingJwtToken(
          credential.accessKey,
          credential.secretKey,
          nowSeconds: DateTime.now().millisecondsSinceEpoch ~/ 1000,
        );
        // 官方任务列表查询探活 (只读, 不创建任务、不花额度)。
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.klingai.com/v1/videos/text2video',
          queryParameters: <String, Object>{'pageNum': 1, 'pageSize': 1},
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $jwt'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        // Kling 业务失败也回 HTTP 200 + code 非 0, 必须自己判。
        if (resp.data is! Map || (resp.data as Map)['code'] != 0) {
          throw ThirdPartyConnectException(
            tr('Kling 拒绝了这对密钥, 请确认 AccessKey 和 SecretKey 没填错'),
          );
        }
        // 无展示名, 身份认 AccessKey 哈希: 同凭据重连不新增。
        return _requireStableIdentity(
          def,
          tr('账号'),
          klingStableId(key),
        );
      case 'replicate':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.replicate.com/v1/account',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          replicateAccountLabel(resp.data),
          replicateStableId(resp.data),
        );
      case 'hugging-face':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://huggingface.co/api/whoami-v2',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          huggingFaceAccountLabel(resp.data),
          huggingFaceStableId(resp.data),
        );
      default:
        throw ThirdPartyConnectException(trf('{0} 即将支持, 还不能连接', <Object?>[def.name]));
    }
  } on ThirdPartyConnectException {
    rethrow;
  } on DioException {
    // 不透传 Dio 异常细节 (可能带请求头), 只给类别文案。
    throw ThirdPartyConnectException(trf('连不上 {0}, 请检查网络后重试', <Object?>[def.name]));
  }
}

void _throwForStatus(ThirdPartyConnectorDef def, int? statusCode) {
  if (statusCode == 200) return;
  if (statusCode == 401 || statusCode == 403) {
    throw ThirdPartyConnectException(trf('{0} 拒绝了这个密钥, 请确认密钥没填错、没过期', <Object?>[def.name]));
  }
  throw ThirdPartyConnectException(
    trf('{0} 校验失败 (HTTP {1}), 请稍后重试', <Object?>[def.name, statusCode ?? tr('未知')]),
  );
}

/// Microsoft Graph 校验: GET /me 拿账号标识; 带 [probePath] 时
/// 再探一个服务专属端点, 证明令牌带对应权限 ([scopeHint]),
/// 否则 Outlook/Teams 会被只有 User.Read 的令牌冒充连上。
Future<ThirdPartyVerifiedIdentity> _verifyMicrosoftGraph(
  Dio client,
  ThirdPartyConnectorDef def,
  String key, {
  String? probePath,
  String scopeHint = '',
}) async {
  final String token = normalizeBearerToken(key);
  _requireCleanToken(
    token,
    trf('{0} 访问令牌格式不对, 请重新粘贴完整令牌', <Object?>[def.name]),
  );
  final Options options = Options(
    headers: <String, String>{'Authorization': 'Bearer $token'},
  );
  final Response<dynamic> resp = await client.get<dynamic>(
    'https://graph.microsoft.com/v1.0/me',
    queryParameters: <String, String>{
      '\$select': 'id,displayName,mail,userPrincipalName',
    },
    options: options,
  );
  if (resp.statusCode == 401 || resp.statusCode == 403) {
    throw ThirdPartyConnectException(
      trf('{0} 拒绝了这个令牌, 访问令牌可能已过期, 请重新获取后粘贴', <Object?>[def.name]),
    );
  }
  _throwForStatus(def, resp.statusCode);
  // /me 身份门先过, 再探服务权限; 200 身份未确认不落盘 (B2)。
  final ThirdPartyVerifiedIdentity identity = _requireIdentity(
    def,
    microsoftAccountLabel(resp.data),
    microsoftStableId(resp.data),
  );
  if (probePath != null) {
    final Response<dynamic> probe = await client.get<dynamic>(
      'https://graph.microsoft.com/v1.0$probePath',
      queryParameters: <String, String>{'\$select': 'id,displayName'},
      options: options,
    );
    if (probe.statusCode == 401 || probe.statusCode == 403) {
      throw ThirdPartyConnectException(
        trf('{0} 令牌缺少 {1} 权限, 请换带这个权限的令牌后重试', <Object?>[
          def.name,
          scopeHint,
        ]),
      );
    }
    _throwForStatus(def, probe.statusCode);
    // 探针 200 也要验形状: Outlook 须 mailFolder id+displayName,
    // Teams 须 value 为列表 (空团队合法), error 形状一律拒绝。
    final Object? probeData = probe.data;
    bool probeOk = false;
    if (probeData is Map && !_hasErrorField(probeData)) {
      if (def.id == 'microsoft-teams') {
        final Object? value = probeData['value'];
        probeOk = value is List && value.every((Object? e) => e is Map);
      } else {
        probeOk = _stringId(probeData['id']) != null &&
            _cleanField(probeData['displayName']) != null;
      }
    }
    if (!probeOk) {
      throw ThirdPartyConnectException(
        trf('{0} 校验失败: 没确认到账号身份, 请确认令牌没填错后重试', <Object?>[def.name]),
      );
    }
  }
  return identity;
}

/// 自定义连接器: 用户自己加的服务 (名称/说明/服务地址/图标)。
/// 定义与密钥都只存本机安全存储; 图标为用户上传图片的 base64
/// (限大小), 没上传时页面用默认专属图标。
