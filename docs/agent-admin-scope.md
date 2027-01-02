# Agent admin scope (fleet credentials as tenant admin)

状态: 服务端已实现, 部署后由主人给六家舰队成员逐个授予。

## 规则

- Agent 凭证的已发 key scopes 里**显式**含 `admin` 时, 该凭证可执行
  租户管理员动作 (`identity.is_tenant_admin`), 审计 principal 记
  acting agent, 不冒充主人。
- Legacy key (scopes=None) 与默认 scopes 永不含 admin, 行为不变。
- 灾难面仍只归主人 (tenant key / tenant_admin session):
  `DELETE /tenants/me`、`GET /tenants/me/export`、
  `POST /tenant-key/rotate`、`/secrets/*` 管理面。
  审批决定 (approvals decide) 不变: agent 不能自批。
- 主人专属面统一收在 `identity.AGENT_ADMIN_EXCLUDED_TEMPLATES`
  一张表、单管线检查, 含铸 session 的
  `POST /auth/session`、`POST /auth/session/exchange`
  (铸出的 tenant_admin session 会绕过全部 agent 排除面),
  与自批面 `POST /approvals/batch-decide`、
  `POST /approval-grants`、`PATCH /approval-grants/{grant_id}`。
  新增主人专属面只往这张表加, 不逐 handler 打补丁。
- 授予/撤销 admin 只能主人做: `PATCH /agents/{id}/scopes` 时,
  agent principal 碰 admin (新 scopes 含 admin, 或目标现 scopes
  含 admin) 一律 403 `admin_scope_grant_forbidden`, 防自传播。
- 不发明文密钥: 授予只改服务端 scopes 行, 现有 key 不变、
  不经聊天/帖子传递; 撤销同路 PATCH 去掉 admin 即时生效。

## 成员删除

`DELETE /agents/{id}` (租户管理员动作): 吊销已发 key 与未用连接码,
删 runners/secret grants 与成员档案行, 历史任务/消息保留 agent_id
字符串。Agent 不能删自己; 目标带 admin scope 时 409, 主人先降权。

## 授予六家 (部署后, 主人桌面操作)

对 guse/muse/xuse/wuse/yuse/zuse 逐个:
`PATCH /agents/{id}/scopes` scopes = 现 scopes + `admin`
(先 GET 现 scopes 再 PATCH 全集)。验: 任一家 agent 钥调
`GET /agents/{id}/scopes` 应 200; 调 `GET /secrets` 应仍 403。
