# Hubay 测试地图: 套件、pins 与缺口清单

状态: 现状盘点 (2026-12-29 ET, 基线 main 3b0f3ae)。本文只登记
「现在怎么测、版本钉在哪、缺什么」, 不改任何 workflow/依赖;
缺口修复另立卡分派。证据等级按舰队规矩 G-39: 本文结论为
Code (亲读 workflow/依赖文件) + Local probe (本地计数/守卫直跑),
CI 全绿也只是 Local probe, 真机/生产未测一律 UNKNOWN。

## 1. 套件地图

| 套件 | 位置 | 规模 (2026-12-29 计数) | 本地跑法 | CI |
|---|---|---|---|---|
| Hub 后端单测 | `fleet-kit/tests/test_*.py` | 182 文件 / 约 2830 个 test 函数 | `cd fleet-kit && python -m pytest tests/ -q` (覆盖率加 `--cov=app`, 需 pytest-cov) | fleet-kit.yml `test` job; 覆盖率在独立 `coverage` job 并行出报告 (G8, 只报告不设门) |
| 根 taskflow | `tests/test_taskflow_step1.py` | 1 文件 | `python -m unittest tests.test_taskflow_step1 -v` | fleet-kit.yml (同 job) |
| 根 fleet P0 | `tests/test_fleet_p0.py` | 1 文件 / 20 测 | `python -m unittest tests.test_fleet_p0 -v` | fleet-kit.yml (同 job, G6 已入) |
| Prototype | `prototype/tests/` | 5 文件 / 20 测 | `python -m pytest prototype/tests/ -q` (依赖同 fleet-kit requirements) | fleet-kit.yml (同 job, G6 已入) |
| 代理池单测 | `tests/test_proxy_pool.py` | 1 文件 (stdlib only) | `python -m unittest tests.test_proxy_pool -v` | proxy-pool.yml |
| Green-path demo | `fleet-kit/demo.sh` | 无模型密钥冒烟 | `cd fleet-kit && bash demo.sh` | fleet-kit.yml `test` job |
| HTTP 集成示例 | `fleet-kit/examples/http_quickstart.py` | 真起 uvicorn + curl /health | 见 fleet-kit.yml 步骤 | fleet-kit.yml `test` job |
| Docker 冒烟+持久化 | `fleet-kit/scripts/docker_smoke.py` | compose 起 Hub, 重启验数据 | 见 fleet-kit.yml `docker` job | fleet-kit.yml `docker` job |
| Flutter 单测/widget | `flutter-app/test/*_test.dart` | 88 文件 / 约 1233 个 test/testWidgets | `cd flutter-app && flutter test` (覆盖率加 `--coverage`) | flutter-app.yml `analyze-test`, 附 lcov 报告 (G8, 只报告不设门) |
| Flutter 静态分析 | `flutter-app/` | — | `flutter analyze --no-fatal-infos` | flutter-app.yml `analyze-test` |
| Windows 构建+内嵌 Hub 冒烟 | `flutter-app/windows/hub_smoke.ps1` | windows runner 真编译 | 只能靠 CI (Linux 本机编不了) | flutter-app.yml `build-windows` |
| Chrome 扩展 | `chrome-extension/test/*.test.mjs` | 2 文件 | `node --test chrome-extension/test/events.test.mjs chrome-extension/test/event-refresh.test.mjs` + `node --check` 全部脚本 + manifest JSON 校验 | chrome-extension.yml |
| 文档地图守卫 | `fleet-kit/tests/test_docs_map.py` | docs 每篇恰登记一次+链接可达 | `cd fleet-kit && python -m pytest tests/test_docs_map.py -q` | 随 fleet-kit 套件 (docs/** 变更亦触发) |

CI 触发面 (path filter): fleet-kit.yml 覆盖 `fleet-kit/**`、
`octopus/**`、`tests/test_taskflow_step1.py`、`tests/test_fleet_p0.py`、`prototype/**`、`docs/**`;
flutter-app.yml 覆盖 `flutter-app/**`、`fleet-kit/**`、
`octopus/**`; chrome-extension.yml / proxy-pool.yml 只覆盖
各自路径; release-upload.yml 仅手动 dispatch, 不是测试门。

## 2. Pins 现状 (版本钉在哪)

### 2.1 GitHub Actions (SHA pin 为主)

| Action | Pin | 出现 |
|---|---|---|
| actions/checkout | `3d3c42e5…` # v7 | 全部 workflow, 共 7 处 (G2 已统一; G8 coverage job +1) |
| actions/setup-python | `6d4fd22b…` # v7 | 3 处 |
| actions/setup-node | `8fccf151…` # v7.2.0 | 1 处 (G2 顺带升级) |
| subosito/flutter-action | `1a449444…` # v2 | 2 处 |
| actions/upload-artifact | `ea165f8d…` # v4 | 5 处 (含 G8 两份覆盖率报告) |
| actions/download-artifact | `d3f86a10…` # v4.3.0 | release-upload, 1 处 (G1 已 SHA pin; 不升 major, 与 upload-artifact v4 配对) |

### 2.2 工具链与 runner

| 项 | Pin | 备注 |
|---|---|---|
| Python | `3.12` (minor) | fleet-kit / proxy-pool / flutter 内嵌载荷; 内嵌运行时另有精确 pin: CPython 3.12.10 embeddable + SHA-256 校验 (`flutter-app/windows/build_hub_payload.ps1`), cloudflared 同样 SHA-256 校验 |
| Node | `24` (major) | chrome-extension |
| Flutter | `3.50.2` 精确, channel stable | flutter-app 两 job 一致; pubspec `sdk: >=3.4.0 <4.0.0` |
| Runner | `ubuntu-24.04` 精确 | fleet-kit / proxy-pool |
| Runner | `ubuntu-26.04` / `windows-2025` 精确 | chrome-extension / flutter-app / release-upload (G3 已钉; 按钉版时 `-latest` 现行指向等值钉, 不降级; 镜像内工具仍周更漂移, 见 G11) |

### 2.3 依赖

| 项 | Pin 方式 |
|---|---|
| `fleet-kit/requirements.txt` + `requirements.lock` | 直接依赖 7 个 `==` 精确版 (fastapi/uvicorn/pydantic/starlette/httpx/cryptography/mcp); 安装走 uv universal 全传递 lock (33 包, Python 3.12, 含 Windows wheel/pywin32 hash) + `pip install --require-hashes` (G4 已修); Docker/demo/内嵌载荷同走此 lock |
| `fleet-kit/requirements-dev.txt` + `requirements-dev.lock` | pytest==9.2.0 + pytest-cov==7.1.0 (G4 从生产拆出); CI test/coverage 两 job 装 dev lock (41 包, 约束到生产 lock 同版) `--require-hashes`; 不进生产镜像/内嵌载荷 |
| `prototype/requirements.lock` | prototype 5 直接依赖的全传递 hash lock (17 包, 约束到生产 lock 同版), Dockerfile `--require-hashes` |
| `fleet-kit/requirements-codex.txt` + `requirements-codex.lock` | `openai-codex==0.178.0` 精确 + 全传递 hash lock (8 包, 约束到生产 lock, pydantic 同版), 可选件, 仅 Hub 主机显式启用时 `--require-hashes` 装 |
| `flutter-app/pubspec.yaml` | caret 范围 (`^x.y.z`); 精确版靠已提交的 `pubspec.lock` 锁定, CI `flutter pub get --enforce-lockfile` 强制 lock 一致 (G5 已修) |
| 应用版本 | 唯一来源 `flutter-app/pubspec.yaml` 的 `version` (现 0.1.107+107); `update-manifest.json` 允许落后, 超前 CI 红 |

## 3. 证据等级怎么标 (G-39 落到测试)

- Code: 读了代码/workflow, 只证明写了什么。
- Historical: 旧报告/旧绿, 只证明当时, 过期重查。
- Local probe: 本地单测、合成/mock、CI 全绿都只到这一档;
  Windows runner 真编译仍是 CI 环境, 不是用户真机。
- Real input: 真机/生产/真实数据/用户真实路径实际跑过。
  本仓当前真机面 (桌面真机操作、生产 Hub 真实流量、FCM/Sentry
  真投递) 一律 UNKNOWN, 不得用 CI 绿升级表述。
- 交付标注示例: 「fleet-kit 套件 CI exact-head 全绿
  (Local probe); 真机 UNKNOWN」。

## 4. 缺口清单 (按风险排序, 修复另立卡)

| # | 缺口 | 证据 | 建议 |
|---|---|---|---|
| G1 已修 | `actions/download-artifact@v4` 仅 tag 未 SHA pin, 是全仓唯一未 pin 的 action, 且在发版上传路径上 (contents: write) | Code: release-upload.yml | SHA pin 并注释版本, 与其余 action 同规 |
| G2 已修 | checkout 两版并存: chrome-extension v4, 其余 v7 | Code: 5 个 workflow 对照 | 统一 v7 SHA, 顺带核 setup-node v4 是否升级 |
| G3 已修 | runner 浮动: ubuntu-latest/windows-latest 与 ubuntu-24.04 精确并存, 镜像漂移可让绿变红或掩盖问题 | Code: §2.2 | 已按现行 latest 等值钉 ubuntu-26.04/windows-2025; 镜像周更工具漂移仍在 (G11) |
| G4 已修 | requirements 精确版无 `--require-hashes`, 依赖包被替换时无校验; pytest 混在生产 requirements | Code: requirements.txt | 已拆 prod/dev: 四份 uv universal hash lock (prod 33/dev 41/prototype 17/codex 8 包), 全部安装面 (CI/Docker x2/demo/内嵌载荷/codex 文档) `--require-hashes`; 载荷不再过滤排除, 直读生产 lock; 守卫 `tests/test_requirements_hashes.py`; 改 pin 后按 requirements 头注释命令重生成 lock |
| G5 已修 | pubspec caret + lock, CI `flutter pub get` 未 `--enforce-lockfile`, lock 与 pubspec 不一致时 CI 可能静默改 lock 解析 | Code: flutter-app.yml | 两处已加 `--enforce-lockfile`; lock 不一致时 CI 红, 须本地 pub get 更新 lock 后提交 |
| G6 已修 | 未入 CI 的测试: `tests/test_fleet_p0.py`、`prototype/tests/` (5 文件) 无 workflow 引用, 改 octopus/fleet 时不跑 | Code: workflows 全文无引用 | 两套已入 fleet-kit.yml path+步骤 (prototype 依赖为 fleet-kit requirements 子集同 pin); prototype 归档/删除另议 |
| G7 已修 | chrome-extension 测试文件清单硬编码在 workflow 里, 新增 `*.test.mjs` 不会自动跑, 静默漏测 | Code: chrome-extension.yml | 已改 glob `node --test 'chrome-extension/test/*.test.mjs'` (目录式本地实测 MODULE_NOT_FOUND, 不可用) |
| G8 已修 (报告) | 无覆盖率度量/门禁 (pytest-cov、flutter --coverage 均未接), 覆盖退化不可见 | Code: workflows 无 coverage | 已接报告不设门: fleet-kit 独立 `coverage` job 并行跑 `--cov=app` (term+XML+JSON, Summary 显示总 %, artifact `coverage-python` 留 14 天, timeout 30; 带覆盖率单测实测拖慢一倍以上故不进 test job; 根 unittest/prototype 不在报告内), flutter `test --coverage` (lcov, Summary 显示总 %, artifact `coverage-flutter`); 无 `--cov-fail-under`/门槛, 基线稳定后再议门 |
| G9 | 无 flutter `integration_test/`、无 golden 测试; UI 回归靠 widget 单测+截图验收, 真机 UNKNOWN | Code: 目录不存在 | UI 大改前评估 golden; 真机清单按 04 清单口径逐项销 UNKNOWN |
| G10 | `flutter analyze --no-fatal-infos`: info 级告警不红 (起因: Flutter 3.50 material 弃用 info 且替代包不存在, workflow 内有注释) | Code: flutter-app.yml 注释 | SDK 升级后复查该豁免是否可撤, 勿长期化 |
| G11 | 工具链只钉 minor/major: Python 3.12、Node 24, patch 漂移; Flutter 精确但无 SDK 校验和 | Code: §2.2 | 评估 setup-python/node 钉 patch 的维护成本, 至少记录为已知漂移面 |
| G12 部分已修 | path filter 盲区: 根 README、tests/test_fleet_p0.py、prototype/** 变更不触发任何测试 workflow | Code: §1 触发面 | p0/prototype 已随 G6 入 fleet-kit.yml path; 根 README 仍不触发 (纯文档, docs/** 守卫不覆盖根 README) |

注: G1-G12 为盘点结论 (Code), 未逐项实测修复可行性;
每项开工前按 G-39 重查现状, Historical 不当现状。
