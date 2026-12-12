# 2026-12-10 · 零弹窗直进 Vixi 渐进式新用户引导、智能 CLI 探测与无损 Skills 软链迁移

- **适用版本 / 分支**：`v0.1.2` · `feat/veeco-v0.3.0`
- **涉及模块**：`workbench/providers.py`、`workbench/custom_agents.py`、`workbench/skills.py`、`workbench/server.py`、`static/app.js`、`static/bot.js`、`static/views.js`、`static/onboarding.js`、`static/skills.js`、`static/workflow_hub.js`、`static/app.css`、`tests/test_providers_onboarding.py`、`tests/test_custom_agents_and_models.py`、`tests/test_skills.py`、`tests/flow_review/branches.py`、`tests/verify_progressive_onboarding_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 移除首次打开自动弹出的 `100vw × 100dvh` 全屏声呐雷达遮罩，改为零弹窗直进 Vixi 主界面 | 底层探测仅只读检查 `PATH` 常用 AI CLI 可执行文件与本机回环模型端口（`11434 / 8000 / 1234`），完全不触碰 `~/Documents`、`~/Desktop`、`~/Downloads` 等受 macOS TCC 保护的个人目录；移除全屏雷达并明确提示「无需文件夹权限、不扫描个人目录」。 |
| 全新环境首次启动静默幂等自动启用已装内置 CLI（`auto_bootstrap`），零引擎卡撑满消息列宽并补齐骨架屏探测态 | 首次进入自动启用已装内置 CLI（0 点击开聊）；零引擎接入卡与就绪条取消 `630px` 窄宽上限，撑满聊天消息列全部宽度；右上角 `本机 CLI / 本地模型` 与 `API Key 直连` 页签补齐单色终端与密钥 SVG 图标，删去冗余副标题、未启动服务提示与多余次级跳转；自动探测与手动重测期间渲染实时状态条与双列微光骨架磁贴（`.bot-ob-tile-skel`），消除工具列表异步跳变。 |
| 重构「接入新 Agent」弹窗为克制双栏自适应双列网格 + 内置引擎原生识别防呆 | 收敛为 `本机 CLI 与模型` 与 `外部 IDE / Agent 自助注册` 两栏：检出 ≥4 项工具时自动切换双列紧凑网格（详情收进悬浮 `title`）；输入 `codex` / `claude` / `agy` / `gemini` 直接命中 `builtin_native` 原生开关，不再误抓 `--help` 拼接 `-p {prompt}`；外部注册页默认仅展示接入指令，一次性令牌与接口明细折叠进 `<details>`。 |
| 精简本机 Skills 入口为单按钮「一键同步本机 Skill」，采用点击触发的阻塞式扫描与软链同步弹窗 | 首屏进入 Vixi 时不再后台静默遍历 `~/` 各工具千级 Skill 目录；内嵌引导底部收敛为极简单行提示 + 单按钮 `一键同步本机 Skill`，点击后弹出阻塞式进度弹窗（扫描与建立软链期间锁定 `Esc`、遮罩与关闭按钮防并发半同步），依次执行 `GET /api/skills/migration` 全量目录扫描与 `POST /api/skills/migrate` 无损软链分发，完成后自动解锁并展示同步汇总。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 零引擎验通失败若先落库 `worker_enabled=true` 会导致内嵌接入卡提前消失 | `botobconnectapi` 在保存后立即调用 `/api/providers/test` 做真实连通校验；若校验失败自动回滚新建连接或停用 `worker_enabled`，保留卡片原地展示错误。 |
| 先探测本地模型再打开「接入新 Agent」弹窗时漏扫生态 CLI | `refreshLocalModelDiscovery` 曾提前写入非空 `onboardingUi.scanResult = {agents: [], local_models: [...]}`，导致弹窗以 `!onboardingUi.scanResult` 判断时跳过 CLI 扫描；改为独立布尔标记 `onboardingUi.agentsScanned` 精确追踪 CLI 扫描完成态。 |
| 后台轮询（`quietPoll`）或异步加载 Skills 迁移摘要时可能引发 DOM 子节点错位或打断输入焦点 | 在 `_botPatchElementInPlace` 中为 `.bot-ob-card` 与 `.bot-ob-ready-strip` 统一采用整块原子更新，并在聚焦输入或打开 `#apPopover` 时跳过后台静默轮询覆盖。 |

## 验证证据

- **离线 / 自动化回归**：
  - `bash scripts/verify.sh --ci`（全仓 Python/JS 语法、CSP 零内联样式与零裸 `<select>`、三端静态白名单、Node 单测与全量 Python `unittest`）。
  - `PYTHONPATH=. python3 -m unittest tests/test_providers_onboarding.py tests/test_skills.py tests/test_custom_agents_and_models.py`（覆盖 `auto_bootstrap`、内置 CLI 原生识别防呆、`inspect_skill_migration` 与 `migrate_ecosystem_skills` 无损软链及冲突跳过幂等性）。
  - `PYTHONPATH=. python3 tests/verify_progressive_onboarding_ui.py`（端到端验证桌面亮/暗、移动端 `390×844`、Vixi 内嵌 Skills 迁移提示、新版「接入新 Agent」双栏弹窗、`codex` 原生识别、`设置 → Skills` 迁移横幅与弹窗，并用 `read_file` 逐张完成真图视觉复核）。
