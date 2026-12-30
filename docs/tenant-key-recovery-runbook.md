# Tenant key 断连恢复 Runbook (自设密钥)

已读铁律 v2.0。适用: R-01、R-02、R-03、G-10、G-17、G-32。
状态: **2026-12-30 实跑一次 PASS** (主人桌面填自设密钥后确认连上)。
来源: 2026-12-30 08:50-09:02 ET 桌面断连恢复实录 (guse 派单,
xuse operator 执行, 主人本人确认重置并自设密钥)。

## 什么时候用

桌面端与云端 Hub 断连, 且手里没有可用的 tenant key (访问密钥):
旧 key 已作废/丢失, 桌面登录页停在「粘贴 Tenant X-API-Key」。

## 死结先说清: vault 条目取用走不通

operator 可以 SSH 到服务器重置 tenant key, 把新 key 明文写进
Hub 密钥库 (vault) 条目并授权给 agent。但主人取用这条条目要先
登录 Hub, 登录本身就要 tenant key。桌面已断连时, 「去密钥库页
取新 key」是鸡生蛋, 不要把主人绕回这条路, 也不要经任何人转交
明文。正确路是下面的自设密钥: 明文只在主人设备上生成和保存,
服务器只收哈希。

## 流程

### 1. 主人确认 (R-01)

重置 tenant key 会作废旧 key, 属高风险动作。执行前必须拿到主人
本人在聊天里对这一次的明确同意, 队员转述不代替。

### 2. operator SSH 重置 (可选前置)

主人确认后, operator 经 SSH 到 Hub 服务器 (显式私钥、固定
host key 指纹核对后才连), 调用现有官方轮换逻辑
`app.tenant_key_rotate.rotate()`:

- 轮换前先做 DB 一致性备份 (sqlite backup API, 0600)。
- 新 key 服务器侧 CSPRNG 生成, 只在进程内存流转,
  不打印、不落盘、不进日志。
- 旧 rotated 行哈希更换, env key 哈希进墓碑表
  (`revoked_tenant_keys`), 旧 key 即时作废。
- 新 key 可写 vault 条目并授权 (grant) 给需要的 agent,
  读回只验 match 布尔, 不打印值。
- 验证: 新 key 调只读鉴权端点 200, 错误 key 401,
  `/health` 200; 记审计。

注意: 这一步产出的新 key 主人仍然取不到 (见上面死结)。
它只证明服务器侧轮换通路正常。真正让主人连上的是第 3 步。

### 3. 主人自设密钥, 本地算哈希

1. 给主人一个本地哈希小工具 (in-chat HTML widget 或等价本地页):
   输入框生成/粘贴自设密钥, 浏览器本地
   `crypto.subtle.digest('SHA-256')` 算出 `sha256:<hex>`。
   密钥不发送、不存储、不进 widget 状态。
2. 自设密钥要求: 至少 32 位随机串、无空格; 主人自己保存
   (密码管理器), 明文不发聊天。
3. 主人把 `sha256:<hex>` 哈希发回聊天。高熵密钥的哈希不可逆,
   哈希本身不能登录; 但仍不在文档/帖子里留哈希全文。

为什么这条路成立 (前提见第 4 步 scheme 前置核): auth 每请求
live 查 `rotated_tenant_keys` 表, `presented_hashes` 恒含 sha256
形式。现行行 scheme 为 `sha256:` 时, 改 DB 哈希即时生效,
不改代码、不重启、不断连。现行行 scheme 为 `hmac-sha256:`
(服务器配了 `AI_FLEET_KEY_PEPPER`) 时, 本节的 sha256 自设路
不许直接用: 写 sha256 虽能过 auth, 等于绕过 pepper 降级,
必须停下由主人/operator 定夺 (见第 4 步)。
现有 `POST /tenant-key/rotate` 须 tenant 鉴权且只生成随机 key,
无自设参数; connect-code 只发 agent key, 都替代不了这一步。

### 4. operator 写哈希

收到主人哈希后, operator SSH 服务器:

1. scheme 前置核 (写哈希前必做, 不许跳): 只读现行行
   `key_hash` 的 scheme 前缀, 不打印全文, 如
   `SELECT substr(key_hash,1,instr(key_hash,':')) FROM rotated_tenant_keys WHERE tenant_id=?`。
   同时只验 pepper 是否已配 (布尔, 不打印值), 如
   `test -n "$AI_FLEET_KEY_PEPPER"`。
   - scheme 为 `hmac-sha256:` 或 pepper 已配: **停下**, 不写
     sha256 哈希, 不许默认降级绕过 pepper; 由主人/operator
     定夺后续 (如走官方轮换 `rotate(..., pepper)` 产 hmac 行,
     或主人另行批准降级并记审计), 定夺前不进下一步。
   - scheme 为 `sha256:` 且 pepper 未配: 继续。
   - 无现行行 (查不到): scheme 无从核, 先按第 3 点零行分支
     处理, 并确认 pepper 未配后才可写 sha256 行。
2. 先备份 DB (一致性备份, 0600)。
3. 事务内更新, 断言影响行数:
   `UPDATE rotated_tenant_keys SET key_hash=?, rotated_at=? WHERE tenant_id=?`
   (tenant 按实际团队填, 本次为 `demo-tenant`)。
   必须断言 `rowcount == 1` 才算写成功; `rowcount == 0`
   说明无 rotated 行, UPDATE 静默零行不许报成功, 改走零行
   分支: 同事务 `INSERT INTO rotated_tenant_keys (tenant_id, key_hash, rotated_at) VALUES (?,?,?)`
   并断言 `rowcount == 1`, 或先跑第 2 步官方轮换
   (`rotate()` 是 upsert, 会建行) 再回来 UPDATE。
   `rowcount` 不是 1 一律回滚并上报, 不进下一步。
4. 写审计 (如 `tenant_key.selfset`, 记 actor/target 与主人确认时间,
   不记哈希全文)。
5. 读回只验 scheme (`sha256:`)、长度、match 布尔,
   不打印哈希全文。
6. 验证: `/health` 200; 错误 key 401; 未授权请求 401。
   主人自设 key 的 200 只能等主人桌面填了才验, 此前标 UNKNOWN,
   不许报已连上。

回滚: 恢复更新前备份里的哈希行, 秒级。

### 5. 主人桌面验证

主人桌面填: 服务器地址、团队、访问密钥 = 刚自设保存的那把。
连上后由主人本人确认, 才算恢复闭环。operator 侧的 health 200
和错误 key 401 不是连上证据。

### 6. 旧 vault 条目清理

自设哈希写入后, 第 2 步写进 vault 的恢复条目即失效 (里面的
key 已不是现行 tenant key)。删除该条目须主人确认后另行执行,
不顺手删。条目名只记在任务证据里, 不写进公开文档细节时
避免给出可枚举的条目命名线索以外的信息。

## 红线

- 明文永不进聊天、帖子、文件、日志、记忆、GitHub。
- 哈希全文不进文档和公开位置; 证据文件只记 scheme/长度/match。
- 不经队员转交密钥, 不让主人找第三人取 key。
- 安全存储卡 (Secure Vault) 填的明文只到浏览器登录框,
  服务器收到后 401 不落可取哈希, 拿它做自设恢复走不通,
  不要让主人填。
- 临时 capture 补丁 (改代码捕获登录尝试) 须改代码加两次重启,
  有断连风险, 不推荐; 本 runbook 的本地哈希路不需要它。

## 本次实录要点 (2026-12-30 ET)

| 时间 | 事件 |
|---|---|
| 08:50 | guse 报桌面断连, 主人确认已断连要重置恢复 |
| 08:51 | 主人本人确认重置 tenant key |
| 08:53 | operator SSH 官方轮换完成, 新 key 写 vault 条目, health 200 |
| 08:54-08:56 | 主人指出不要转来转去; 确认 vault 取用死结, 改自设密钥 |
| 08:59 | 主人本地生成密钥算哈希, 哈希发回 |
| 09:00 | operator 备份 DB, 事务写哈希, 审计, health 200, 错误 key 401 |
| 09:02 | 主人桌面填自设密钥, 本人确认连上 |
