# 按审批模式默认自动启动任务并在 Bot 页面增加审批模式选项

- **日期**：2026-12-17
- **分支**：`feat/veeco-v0.5.3`
- **范围**：后端审批模式契约与直启门禁、Bot 输入框入口与设置页双向同步、权限钳制与回归测试

## 背景与决策

- 旧版 Bot 对话链路（`POST /api/agent/chat` → `agent_core.chat_turn` → `harness.turn` → `Draft.persist`）未接入前端审批模式，且存在模型 `auto_start`、复杂度 `L3`、日常反馈 `preparing/routine`、`personal`、`computer_use`、`turn_grant`、`_requires_explicit_review` 等多层串行否决；同时 Bot 对话页 `pill` 输入框缺少审批模式切换入口。
- 按用户显式拍板结果（高于默认 `VEECO-PROD-001` 约束）：
  1. **`自动推进`（`turbo`，默认）**：所有已确定项目的任务一律直启；仅当目标项目无法唯一确定（弹 `draft_project` 选择卡）或用户本轮明确要求先起草（`draft_only`）时停留在待确认。保留硬性技术底线：`latest` 抢占、重复草案幂等、`allowed_lines` 受限会话、`scope.verify`、`private` 标记、非可执行 `local` 引擎排除，以及 `store.confirm` 抛 `Problem` 时的内层 `SAVEPOINT` 回滚。
  2. **`仅只读`（`sandbox`）**：沿用全站约定，与 `turbo` 一样直接自动启动，并写入 `exec_mode: "sandbox"` 与 `meta["task_mode:<cid>"] = "sandbox"`；同时阻断 `task_recall.Continuation` 向非 `sandbox` 任务追加写指令。
  3. **`每次审批`（`review`）**：所有新草案与 `select` 补选项目结果均停在待确认清单。
  4. **持久化与设置页同步**：在 `/api/bot/config` 中以增量字段 `approval_mode`（默认 `turbo`）持久化，与设置页「全局控制 → 新任务」共用 `officeModeOptions` 并双向同步，向后兼容旧字段 `auto_start_low_risk` / `auto_start_feedback`。

## 关键改动

- **后端**：
  - `workbench/bot_hub.py`：新增 `APPROVAL_MODES`、`DEFAULT_APPROVAL_MODE`、`normalize_approval_mode`；`get_config` / `_persist_config` / `update_config` 全部保留并同步 `approval_mode`（同包传入时 `approval_mode` 优先于旧字段；仅传 `auto_start_low_risk` 时不改 `auto_start_feedback` 且 `True` 保留 `sandbox`）。
  - `workbench/session_scope.py`、`workbench/server.py`：`not allow_exec` 的受限会话及 `access_scope == "full"` 且 `allow_host_exec == False` 的会话在 `/api/agent/chat`（及 `/api/bot/dispatch`）统一钳制非 `review` 为 `sandbox`；`/api/agent/chat` 可选接收并严格校验 `approval_mode` 快照。
  - `workbench/agent_core.py`、`workbench/harness.py`：透传 `approval_mode` 至 `harness.turn`、`_decide` 与 `Draft.persist`；`auto_mode` 下保留 `pop("authorization")` / `pop("impact")` 但不再隐式合成 `draft_only=True`，跳过 `only_reads` 与 `turn_grant.review` 避免 `sandbox` 永久阻塞；同步更新 `competing_profiles`（`draft_project`）、`select` 补选、`continue_task` 及 `Draft.persist`；`sandbox` 即使 `draft_only` 也落盘 `task_mode:<cid>='sandbox'`。
- **前端**：
  - `static/bot.js`：新增 `getBotApprovalMode`、`hasResolvedBotApprovalMode`、`setBotApprovalMode`（乐观更新、序号防乱序、在途 `loadBotWorkspace` 保留、失败回滚）与 `_syncBotApprovalPickersDom`；设置页 `botStartPolicyPicker` 复用 `officeModeOptions` 与 `setBotApprovalMode`；修复 `.bot-v4-composer-dock` 局部补丁在 `hasOpenPop` 下误写 `_botDockTemplateHtml` 缓存的问题。
  - `static/agent.js`：`variant === 'pill'` 且 `isBot`（非 `lines` 受限会话）在 `.composer-actions` 发送/停止按钮左侧渲染 `richPicker`（`#botApprovalMode`），复用 `officeModeOptions`。
  - `static/app.js`：`sendAgentMessage` 仅在 `hasResolvedBotApprovalMode()` 为真时附带 `approval_mode` 快照（防冷启动覆盖服务端 `review`/`sandbox`）；监听 `#botApprovalMode` 变更并加入活跃控件保护列表。
- **测试**：
  - 新增 `tests/test_approval_mode_autostart.py`（9 项，覆盖配置兼容/优先级、`turbo`/`sandbox`/`review` 全链路、`draft_project` → `select`、`task_recall` 阻断、`session_scope` 与真实 HTTP `full + allow_host_exec=False` 钳制）。
  - 更新 `tests/test_inline_draft_confirm_and_graded_autostart.py`、`tests/test_secretary_turn_budget.py`、`tests/verify_bot_habits_topbar_ui.py` 及既有假设默认 `candidate` 的旧测试夹具（在 `setUp` 显式设为 `approval_mode="review"`）；在 `tests/test_secretary_smart_harness.py` 中对已被 `approval_mode` 取代的 21 项两轮 `turn_grant` / `only_reads` 旧用例显式标记 `@unittest.skip`。

## 验证与证据

- **语法与静态检查**：`python3 -m py_compile` 通过；`node --check static/agent.js static/bot.js static/app.js` 通过；diff 级 CSP / 裸 `<select>` 检查零违规。
- **离线单测与回放**：`test_approval_mode_autostart.py`（9/9）、`test_routing_replay.py`（460/460）、`test_inline_draft_confirm_and_graded_autostart.py`、`test_secretary_turn_budget.py`、`test_secretary_smart_harness.py`（skip 21 项已取代旧两轮授权用例）及全部受影响旧测试夹具均通过。
- **Playwright 真图与交互验证**：`tests/verify_bot_habits_topbar_ui.py` 通过；独立 Playwright 脚本验证 `#botApprovalMode` 亮色、暗色、`390×844` 窄屏（`bare=0`、无重叠、无溢出）、`review`/`sandbox`/`turbo` 切换、刷新持久化与设置页 `#botStartPolicyPicker` 双向同步，截图已人工复核并归档于任务产物目录。
