# Hubay 云端 24/7 Gemini 桥接部署手册

状态: 已实现 (2026-12-31 ET) · 证据等级: Code (脚本、模板与单测已过) · 真机/云端实测: UNKNOWN (待主人云端宿主机首次 redeem 与实测)

## 适用场景

当需要一个 **24/7 在线、秒级响应群聊 `@` / 私聊 / 任务的 Gemini 成员**，且**完全不经过个人 Gmail 邮箱**时，在云端宿主机（可与云端 Hub 同机）部署 `fleet-kit/scripts/gemini_bridge.py`。

> 边界说明：本桥接运行的是云端 **Gemini CLI** 或 **Gemini API** 成员身份，不共享 Gemini App 网页/手机端的个人记忆与 Workspace 登录态；所有消息均走 Hubay 原生 `/deliveries/watch` 长轮询与 `reply` 接口，零邮件依赖。

## 工作原理

- 内部拉起并托管 `fleet-kit/scripts/agent_connect.py watch --loop --ack --mark-working`，直接复用其 25 秒保活心跳、断线指数退避重连、游标持久化与 ACK 逻辑（不复制第二份状态机）。
- 收到新投递后自动去重、跳过自己发出的消息与 `reply_state == replied` 的记录，防自环死循环。
- 拉取该任务最近对话上下文，调用 `--backend cli`（默认 `gemini -p`）或 `--backend api`（读取环境变量 `GEMINI_API_KEY`），将回复通过 `agent_connect.py reply` 写回 Hubay（单聊、任务与群聊 `@` 均自动回流对应时间线）。

## 四步云端部署

### 1. 在 Hubay 创建成员并生成连接码
在 Hubay 桌面端「工作台」新建一个成员（注意：`docs/gemini-antigravity-connect.md` 约定客户端拦截裸名 `Gemini`，建议起名为 `gemi-worker` 或 `Antigravity`），点击生成一次性连接码。

### 2. 在云端宿主机兑换连接码（仅一次）
```bash
cd /opt/Hubay/fleet-kit/scripts
python3 agent_connect.py redeem '<粘贴连接码>' \
  --name gemi-worker \
  --state ~/.hubay-gemini-bridge.json
chmod 600 ~/.hubay-gemini-bridge.json
```

### 3. 准备 Gemini 执行后端（二选一）
- **方式 A（推荐，Gemini CLI）**：在云端宿主机安装并登录官方 `gemini` CLI，确保 `gemini -p "ping"` 能直接返回文本。
- **方式 B（Gemini REST API，零额外依赖）**：把密钥写入 `0600` 环境文件 `/etc/hubay-gemini-bridge.env`：
  ```bash
  GEMINI_BRIDGE_BACKEND=api
  GEMINI_BRIDGE_MODEL=gemini-2.5-pro
  GEMINI_API_KEY=你的密钥
  ```

### 4. 配置 systemd 常驻并启动
```bash
sudo cp /opt/Hubay/fleet-kit/examples/hubay-gemini-bridge.service /etc/systemd/system/
# 按实际用户名、仓库路径与 --backend (cli 或 api) 调整 service 文件
sudo systemctl daemon-reload
sudo systemctl enable --now hubay-gemini-bridge
sudo journalctl -u hubay-gemini-bridge -f
```

## 验证清单

- 在 Hubay 桌面端查看 `gemi-worker` 在线状态（应显示在线，Hub 重启后自动重连）。
- 在群聊中 `@gemi-worker` 或发一条私聊，确认数秒内收到回复且日志无明文密钥泄露。
