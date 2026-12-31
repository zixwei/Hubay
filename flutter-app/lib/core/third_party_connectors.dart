import 'dart:convert';

import 'package:flutter/foundation.dart' show debugPrint;

import 'package:crypto/crypto.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'api_client.dart';
import 'config.dart';
import 'connector_cloud_sync.dart';
import 'connector_sync_pipeline.dart';
import 'data_pay_probes.dart';
import 'l10n.dart';

/// 第三方连接器 (GitHub / Google Workspace 等)。
///
/// 安全边界 (硬规矩):
/// - 密钥只存本机安全存储 (flutter_secure_storage, Windows 上走
///   DPAPI), 绝不发给 Hub、绝不进日志/报错文案、绝不回显明文。
/// - 连接 = 先拿密钥向对方官方接口验一次 (whoami), 验通才落盘;
///   验不通不保存, 报错只说原因类别, 不带密钥与响应原文。
/// - 断开 = 删掉本地密钥与连接记录, 不留残留。
/// - 同一连接器可连多个账号: 每账号独立条目、独立密钥、独立断开;
///   同一账号重连只更新它自己的密钥, 不覆盖别的账号。
/// - Google Workspace / Gmail 支持官方 OAuth 一键登录 (loopback PKCE,
///   只读起步), Notion 支持官方 OAuth 一键登录 (固定 localhost 回调,
///   见 notion_oauth.dart), 令牌包只存本机; 也保留粘贴访问
///   令牌备路, 旧连接兼容不迁移。Slack 走令牌直连官方探活接口。
/// - 数据与支付 (第 4 批): Stripe/Supabase/Firebase 走官方 HTTPS
///   接口验令牌; Shopify/PayPal 复合粘贴 (域名/环境写在同一格里,
///   校验域名与环境); PostgreSQL/MongoDB 手写 SCRAM-SHA-256
///   探活真连真认证 (见 data_pay_probes.dart), 不支持的形态
///   (mongodb+srv 等) 如实报错。全部只做连接与账号状态, agent
///   还不能经 Hubay 读写这些服务的数据, 文案如实标注。
/// - 邮箱连接器当前只做连接与账号状态: 令牌不发 Hub, agent 还不能
///   经 Hubay 读邮件, 页面文案如实标注, 不冒充已打通。
/// - 通讯类 (Discord / Telegram / WhatsApp / Zoom / Microsoft 365 /
///   Outlook / Teams, Slack 已有) 只走官方 API / OAuth: Discord 与
///   Telegram 是官方 Bot API (连 Bot, 不是个人账号, 不碰 self-bot /
///   逆向协议), WhatsApp 是 Meta 官方 Cloud API (Business 平台,
///   不是个人 WhatsApp), Zoom 是官方 OAuth 访问令牌, Microsoft
///   三家是 Microsoft Graph 访问令牌。当前只做连接与账号状态,
///   agent 还不能经 Hubay 收发消息, 文案如实标注。
/// - 品牌 logo (2026-12-22 主人令补齐): 47 家全有官方 logo,
///   取自各家官方域名声明的站点图标文件/官方品牌 CDN, 不改色
///   不重绘, 来源逐家记 assets/connectors/SOURCES.md; azure/jira
///   为母品牌站点图标, salesforce 为官方 32px favicon。通讯类校验必须同时解析到
///   label 与稳定账号 id 才落盘 (200 坏形状 fail-closed), 去重
///   以稳定 id 为键, 与第 2/5 批同口径。
/// - 第 2 批协作 (Dropbox/Airtable/Jira/Linear/Asana/Trello/GitLab/
///   Figma) 走各家官方 API + 用户自带令牌校验; Jira 需站点+邮箱+
///   令牌、Trello 需 API Key+Token, 按 keyHelp 的格式整串粘贴,
///   整串只存本机安全存储。Canva 官方 Connect API/MCP 只走 OAuth
///   且需先注册 Developer Portal 应用, 无个人密钥自带路, 标
///   comingSoon, 不收 client secret。第 2 批 8 家校验必须解析到
///   稳定账号 id 才落盘 (200+坏形状 fail-closed), 去重以稳定 id
///   为键, label 只作展示 (同名不覆盖, 改名不重复)。
/// - 第 3 批 CRM/云/DevOps (Salesforce/HubSpot/Vercel/AWS/Azure/
///   GCP/Sentry) 同样必须解析到服务器确认的稳定 id 才落盘
///   (organization_id / portalId / user 或 team id / STS Account /
///   服务器返回的 tenantId+subscriptionId / 首个可见 projectId /
///   org 数字 id/slug), 200+坏形状一律拒绝且零落盘, label 只作展示;
///   GCP 无可见项目无法区分账号, 拒绝保存不合成共享身份。
///   多字段凭据 (Salesforce/AWS/Azure) 按 keyHelp 的 JSON 整串
///   粘贴, 整串只存本机安全存储。
/// - 第 5 批 AI 媒体 (ElevenLabs/Kling/Replicate/Hugging Face)
///   同样必须解析到稳定 id 才落盘 (user_id / AccessKey 哈希 /
///   username / name), 展示名回退 (套餐/name/fullname/email)
///   只作展示绝不作身份; Runway 官方无稳定 id、Suno 无官方
///   公开 API, 均标 comingSoon, 已存条目仍可列出逐个删除。
/// - 第 6 批社交: 社交平台无官方自带密钥直连路的 (X/Instagram/
///   TikTok/LinkedIn/Reddit) 只占位标注官方 OAuth 即将支持, 不收
///   账号密码、不碰非官方令牌; YouTube 复用 Google 官方 OAuth
///   只读登录, 去重认频道 id (同邮箱不同频道是不同条目, 邮箱
///   相交不得越过频道冲突合并)。

/// 工具页分类分组 (主人 2026-12-22: 三方工具缺少分类)。
/// 顺序即工具页分组展示顺序; 每家连接器必须归一类, 不留无分类。

part 'third_party_connectors_defs.dart';
part 'third_party_connectors_store.dart';
part 'third_party_connectors_store_local.dart';
part 'third_party_connectors_store_pending.dart';
part 'third_party_connectors_store_cluster.dart';
part 'third_party_connectors_store_execute.dart';
part 'third_party_connectors_store_connect.dart';
part 'third_party_connectors_store_save.dart';
part 'third_party_connectors_verify.dart';
part 'third_party_connectors_verify_comms_pay.dart';
part 'third_party_connectors_verify_collab.dart';
part 'third_party_connectors_verify_cloud.dart';
part 'third_party_connectors_verify_bundle.dart';
part 'third_party_connectors_verify_ai.dart';
part 'third_party_connectors_verify_dispatch.dart';
part 'third_party_connectors_custom.dart';
