# 2026-12-07 · 具体模型默认直连（Agent Core 按需开关）与 Veeco 全栈性能优化

- **适用版本 / 分支**：`v0.1.2` · `dev/pc`
- **涉及模块**：
  - 模型直连与 Agent Core 开关：`workbench/providers.py`、`workbench/agents.py`、`workbench/store.py`、`workbench/native_agent.py`、`workbench/agent_core.py`、`static/app.js`、`static/views.js`、`static/onboarding.js`
  - 后端热路径 / SQLite / 状态传输 / 浏览器池：`workbench/workflow_hub.py`、`workbench/custom_agents.py`、`workbench/agy_core.py`、`workbench/usage.py`、`workbench/browser_pool.py`、`workbench/server.py`、`workbench/{task_todolist,task_queue,uploads,knowledge,mcp_server,skills,line_context}.py`
  - 前端与桌面端降耗：`static/app.css`、`static/native_bridge.js`、`desktop/electron/main.js`
  - 规范沉淀与回归测试：`.agents/skills/veeco-dev-skill/`（新增 `references/performance-playbook.md`，新增 `VEECO-ENG-006`、`VEECO-DESK-004`）、`tests/test_model_agent_core_toggle.py`、`tests/test_perf_optimizations.py`、`tests/{test_agy_core,test_providers_onboarding,test_agent_core,test_browser_pool}.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 具体模型（`model:*`）默认关闭 `agent_core`（`False`），改走纯模型直连 I/O；支持提供方级默认开关（`#standaloneAgentCore`）与单任务/会话级开关（`model_params.agent_core` / 级联 `[data-cascade-l3-agent-core]`） | 本地小模型/轻量对话只需直接输入输出；开启 Agent Core 会注入系统提示、工具 Schema、知识库、记忆、文档摘录、`task_todolist` 与 Git diff 快照，显著拖慢本地推理与上下文占用；同时在切换执行器（`agentExecAgent`）时清空残留 `agent_core` 覆写 |
| 对未作用域化的 `turn_user` 统计采用部分覆盖索引 `idx_events_turn_user_task ON events(task) WHERE kind='turn_user'`，并显式 `DROP INDEX IF EXISTS idx_events_kind_task` | 全表 `idx_events_kind_task(kind,task)` 在无 `ANALYZE` 统计时会被 SQLite 查询规划器误选来替代既有 `idx_events_task_kind_id(task,kind,id)`；改为仅覆盖 `kind='turn_user'` 的部分索引既消除了 `server.py` 计数全表扫，又严格保留已有任务事件查询走 `idx_events_task_kind_id` |
| `/api/state` 在 `Handler` 上使用 `_preencoded_payload = (id(result), state_bytes)` 短暂缓存预序列化字节并仍向 `self.reply(200, result, ...)` 传入 `dict` | 在实机 HTTP 请求中避免 `pack(result)` 为算 ETag 与回包各序列化一次，同时兼容单测中直接覆写 `h.reply` 并断言 `state["tasks"]` 等字典键的测试桩 |
| 本地 CLI/配置发现缓存引入“mock 身份旁路”（对比启动时保存的 `_ORIG_WHICH` / 函数原引用）与 `(path, mtime_ns, size)` 校验 | 在保持热轮询 `list_providers` 降至 `1.14ms` 的同时，确保单测中 `patch("shutil.which")`、`patch("_cli_fallback_dirs")`、`patch("_resolve_command")` 立即生效不读脏缓存 |
| 无头浏览器池默认开启 `--disable-gpu --mute-audio --force-device-scale-factor=1`（可通过环境变量覆写），并将默认空闲回收阈值从 30 分钟缩短为 900s（启动 15s 后首轮巡检、每 180s 周期巡检） | 避免隐藏的无头 Chrome 因软件/GPU 合成长期占用 2–4% CPU；`shared` 嵌入式 Electron 槽位及带活跃租约的槽位明确排除在自动回收之外 |
| `/api/state?lite=1` 截断 `notes`（前 200 字、最多 120 条）并省略 `mcp_hub.audit`，前端 `fetchAppState` 保留审计缓存 | 将当前 `.runtime` 实库状态包体积从全量 `943,635 B` 压至 `523,745 B`（缩减 44.5%），在不影响前后端兼容与 ETag 稳定性的前提下降低周期序列化与渲染负载 |
| 前端与 Electron 实施分级轮询及隐藏动画全停（`html.is-win-bg` / `is-win-unfocused` + `scheduleNextRefresh` 2s–15s + Notch 关闭 15s） | 窗口退居后台或最小化时立即暂停 CSS 合成动画并将后端/Notch 状态拉取降至 15s；切回前台即时回补最新状态 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 本地对话仅发简单问候却触发 `oMLX 思考中` 并残留 `调度大脑` 任务清单 | `model:*` 原先默认开启 `agent_core` 且切换直连执行器时未清理先前阶段写入的 `task_todolist:<tid>`。已在 `store.task_action('config')`（`stage == 0` 时重算为 `["直接回复"]` 并清理 todolist）、`store.claim()` 与 `agents._execute_claimed_job()` 直连分支彻底跳过重上下文；在 `native_agent._build_direct_messages` 修复了 `material` 字典元素未取 `body` 导致 `str(dict)` 拼入 Prompt 的缺陷 |
| 直连 `chat_turn` 首条消息出现 Veeco 中文简报 `当前工作范围：**个人工作**...` | `agent_core.create_thread()` 会预置一条 `runtime='briefing'` 的助手消息；当 `use_agent_core=False` 时 `chat_turn` 原查询未取 `runtime` 列导致简报作为 `messages[0]`（`assistant` 角色）直接发给上游模型。现于 `run_provider_direct_turn` 直连路径按 `runtime == 'briefing'` 过滤并丢弃首条非 `user` 历史，已写入 `test_model_agent_core_toggle.py` 回归断言 |
| `meta WHERE key LIKE 'prefix:%'` 单次状态汇总触发 12–16 次全表扫，叠加 `synchronous=FULL` 与默认 2MB 缓存导致 `.runtime` 实库 `snapshot(full)` 耗时 303.7ms | 全仓 11 个模块改为基于主键范围上下界 `meta_prefix_bounds` 的 `meta_prefix_rows()` / `delete_meta_prefix()`，配合 `Store.connect()` 的 `synchronous=NORMAL` / `cache_size=-16000` / `temp_store=MEMORY`；已由 `test_perf_optimizations.py` 用 `EXPLAIN QUERY PLAN` 锁定 |
| 将「本机内存高/偶发卡顿」误归因于 Veeco 与本地模型权重混为一谈 | 实测 `omlx-server` 常驻 `~8.7 GiB RSS`（13.6% 内存）为模型权重常驻占用、空闲 CPU 仅 `0.3–0.5%`；真正空转耗时主要来自未禁用 GPU 的遗留无头 Chrome（早期观测 GPU Helper `96:20` 累计 CPU）与高频重复发现/全表扫。按证据拆分后分别治理并沉淀至 `references/performance-playbook.md` |

## 验证证据

- **离线 / 自动化回归**（均在最终代码改动后执行通过）：
  - `bash scripts/verify.sh --ci`（退出码 `0`）：Hygiene、三端静态白名单、`VERSION` SSOT、`veeco-dev-skill` 完整性、79 个 Python 文件语法、37 个 JS/MJS 文件语法、Node 测试套件（Electron 全屏/链接策略/Tab 状态、Markdown 渲染、Relay、Org Hub）以及 **389 项 Python 单元测试**全部通过（耗时 123.212s）。
  - 专项验证：`tests/test_model_agent_core_toggle.py`、`tests/test_perf_optimizations.py`、`tests/test_speed_and_scheduling.py`、`tests/test_office.py`、`tests/test_browser_pool.py` 全部通过。
  - Playwright UI 与视觉自检（隔离临时库与端口）：
    - 专项 4 场景脚本通过并经图片直读检查：桌面亮色「设置 → 独立模型」`#standaloneAgentCore` 默认不勾选并可持久保存、桌面暗色 Composer 显示 `模型直连`、展开级联 `#apPopover` 展示 `Agent Core 调度` 开关（点击切换状态正确）、`390×844` 移动端无横向溢出；零控制台/页面/CSP 报错，零裸 `<select>`。
    - 已有回归 `tests/verify_composer_and_ctx_picker_ui.py`（5 张截图）与 `tests/verify_project_default_model_ui.py` 通过。
    - （记录既有基线漂移：`tests/ui_model_params_smoke.py` 仍等待已不再作为默认首页的 `#officeCanvas`，`tests/verify_unified_cli_agent_hub_ui.py` 第 307 行仍断言旧默认模型 `GPT-6.2-Sol`，与本次改动无关。）
- **本机运行库 `.runtime` 只读基准与实机核验**：
  - `providers.list_providers` 热调用从冷态 `309.33ms`（早期基线 `340.5ms`）降至 `1.14ms`。
  - `server.snapshot(lite=True)` 从 `48.6ms / 599,470 B` 优化至冷 `36.29ms`、热 `15.95ms / 523,745 B`（连续调用 ETag SHA-256 一致），较全量 `943,635 B` 减少 44.5%；`server.snapshot(lite=False)` 从 `303.7ms` 降至热 `25.71ms`（**11.8× 提速**）。
  - 实库 `EXPLAIN QUERY PLAN` 命中 `SEARCH meta USING INDEX sqlite_autoindex_meta_1 (key>? AND key<?)`、`SCAN events USING COVERING INDEX idx_events_turn_user_task` 及 `SEARCH events USING COVERING INDEX idx_events_task_kind_id (task=? AND kind=?)`；`PRAGMA synchronous=1`、`cache_size=-16000`、`temp_store=2`、`integrity_check=ok`。
  - 无头浏览器池实机检查：`line_bbbbbbbbbbbbbbbbbbbbbbbb` 旧无头进程已退出，`browser_pool.cleanup_idle_slots(max_idle_sec=900)` 返回 `[]` 且未误杀正在活跃租约中运行的嵌入式 `shared` 浏览器；`--headless=new --disable-gpu --mute-audio --force-device-scale-factor=1` 实机启动 CDP 探活通过（`Chrome/158.0.8127.108`）。
  - 按 `VEECO-OPS-004` 重新打包 Electron（如需）并重启 `Veeco.app` 及通过脱离父进程的后台延迟脚本重启 `local.apliot.server`。
