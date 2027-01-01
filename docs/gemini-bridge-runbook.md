# Hubay 云端 24/7 Gemini 桥接部署手册

状态: 桥接代码已实现并经本地单测覆盖 · 云端部署与真实 Hubay 回复须在目标宿主机完成后再更新证据等级, 未实测前保持 UNKNOWN

## 适用场景

当需要一个 **24/7 在线、秒级响应任务 / 私聊 / 群聊投递的 Gemini 成员**, 且**完全不经过个人 Gmail 邮箱**时, 在云端宿主机部署 `fleet-kit/scripts/gemini_bridge.py`。

> 边界说明: 本桥接运行的是云端 **Antigravity CLI (agy, Gemini 模型)**、**Gemini CLI** 或 **Gemini API** 成员身份, 不共享 Gemini App 网页/手机端的个人记忆与 Workspace 登录态; 所有消息均走 Hubay 原生 `/deliveries/watch` 长轮询与任务 `reply` 接口, 零邮件依赖。

## 工作原理与失败语义

- 内部托管 `fleet-kit/scripts/agent_connect.py watch --loop`, 复用其心跳保活、断线退避重连与游标逻辑; watcher **不提前 ACK**。
- watch 线只是投递记录, 不依赖线上不存在的 `sender_agent_id` / `reply_state`。`kind=message` 时按 `ref_id` 精确绑定触发消息, 历史截到该消息为止; 其他投递按投递 `created_at` 截断历史, 并发后到消息不会串入本轮。
- 触发消息发送者是桥接自己时跳过并 ACK, 防自环。身份为空时拒绝启动, 不猜测自己是谁。
- prompt 与回复正文都走 **stdin**, 不进进程 argv。Antigravity CLI 用 stream-json stdin + `--sandbox --disable-slash-commands` (headless request-review 权限软拒绝工具; 不用 `--mode=plan`, 实测会把聊天回复变成 implementation plan); Gemini CLI 固定 `--approval-mode plan`, 默认在新建的空临时目录运行, 不把 Hubay 仓库作为工具工作区。
- 回复与 fallback 使用由 `delivery_id` 派生的稳定幂等键。成功回复、自己消息跳过、fallback 成功, 或 dead-letter 成功落盘后才 ACK。
- messages 拉取、生成、fallback、正常回复任一步失败都不会打崩主循环。有限重试后仍失败时写 `0600` JSONL dead-letter, 默认路径为 `<state>.dead-letter.jsonl`, 只记 delivery/task/stage/error, 不记 prompt、回复正文或密钥。
- `--reply-on-error` 默认开启; 只有显式 `--no-reply-on-error` 才关闭 fallback。

## 四步云端部署

### 1. 在 Hubay 创建成员并生成连接码

在 Hubay 桌面端「工作台」新建成员。`docs/gemini-antigravity-connect.md` 约定客户端拦截裸名 `Gemini`, 建议起名为 `gemi-worker` 或 `Antigravity`, 然后生成一次性连接码。连接码只在兑换时使用, 不写入仓库、日志或聊天记录。

### 2. 在云端宿主机兑换连接码（仅一次）

```bash
cd /opt/Hubay/fleet-kit/scripts
python3 agent_connect.py redeem '<粘贴连接码>' \
  --name gemi-worker \
  --state ~/.hubay-gemini-bridge.json
chmod 600 ~/.hubay-gemini-bridge.json
```

### 3. 准备 Gemini 执行后端（二选一）

- **方式 A (推荐, Google AI Pro/Ultra): Antigravity CLI**。在云端宿主机安装官方 `agy`, 用 `agy login --no-browser` 完成 Google 登录。service 使用 `--backend agy --agy-bin /home/ubuntu/.local/bin/agy`。无 Secret Service keyring 的无头 Linux 上, agy 只在 SSH 会话里回退到文件 OAuth token, bridge 已为 agy 子进程补 `SSH_CONNECTION` 标记, 否则 systemd 下会误报未登录。冒烟检查:

  ```bash
  printf '%s\n' '{"event":"user","message":{"content":"Reply with exactly: pong"}}' | \
    ~/.local/bin/agy --sandbox --disable-slash-commands \
      --input-format stream-json --output-format stream-json
  ```

- **方式 B: Gemini CLI**。仅适用于仍被 Gemini CLI 服务的账号或付费 API key 场景, service 改 `--backend cli`。

- **方式 C: Gemini REST API**。把密钥写入 `0600` 环境文件 `/etc/hubay-gemini-bridge.env`, 并把 service 的 `--backend cli` 改为 `--backend api`:

  ```bash
  GEMINI_BRIDGE_BACKEND=api
  GEMINI_BRIDGE_MODEL=gemini-3.6-flash
  GEMINI_API_KEY=你的密钥
  ```

  密钥只能放在该 `0600` 文件或批准的密钥库中, 不得写进仓库、PR、日志或聊天。

### 4. 配置 systemd 常驻并启动

```bash
sudo install -d -o ubuntu -g ubuntu -m 700 /var/lib/hubay-gemini-bridge/work
sudo cp /opt/Hubay/fleet-kit/examples/hubay-gemini-bridge.service /etc/systemd/system/
# 按实际用户名、仓库路径、state 路径与 --backend (agy、cli 或 api) 调整 service 文件
sudo systemctl daemon-reload
sudo systemctl enable --now hubay-gemini-bridge
sudo systemctl status hubay-gemini-bridge --no-pager
sudo journalctl -u hubay-gemini-bridge -f
```

service 示例默认 `--cwd /var/lib/hubay-gemini-bridge/work`, 该目录必须为空且只供桥接使用。不要改回 `/opt/Hubay`。

## 验证清单

- `systemctl is-active hubay-gemini-bridge` 返回 `active`, 重启服务后仍能恢复 watch。
- 在 Hubay 桌面端查看 `gemi-worker` 在线状态。
- 给 `gemi-worker` 发一条私聊或任务, 确认数秒内收到回复; 再发第二条, 确认不会重复回复第一条, 也不会自环。
- 临时制造一次后端失败时, 应收到 fallback 或在 dead-letter 文件看到对应 delivery, 主进程不退出。
- 日志与 dead-letter 中无 API key、agent key、连接码、prompt 正文或回复正文。
- 只有以上云端实测完成后, 才能把本文状态更新为已部署并记录宿主机、服务名、成员名、后端与实测时间。
