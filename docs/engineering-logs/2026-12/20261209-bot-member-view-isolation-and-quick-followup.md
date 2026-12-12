# 2026-12-09 · Bot 成员切换按 Bot 隔离项目筛选与对话任务卡快捷定向追问

- **背景与问题**：
  - 在左侧 Bot 栏切换不同数字员工（如从 Tiki 切回 Vixi）时，`botState.line` 与 `botState.softLinePrefDismissed` 原先全局共享且未在切换时同步恢复，导致前一个 Bot 选择的右侧看板项目（如 `vmeg-tkp`）与输入框上方的 `默认项目：vmeg-tkp ×` 胶囊残留到新切换的 Bot 视图中。
  - 在 Bot 对话流内点击任务状态栏会进入任务详情页；用户希望直接在对话页的任务卡上快速指定向某个任务追问，避免依赖智能路由误判或反复跳入详情。
- **核心改动**：
  - `static/bot.js`：
    - 新增 `botState.memberViewPrefs`（按 `botId` 持久化 `line`、`softLinePrefDismissed`、`followupTaskId`）及 `_botSaveMemberViewPref()` / `_botRestoreMemberViewPref()`；在 `botselectmember`、新建 Bot、删除当前 Bot、`botV4LinePicker` 变更、`botdismisssoftline`、`botnewchat` 等路径完整隔离与恢复，并在工作线变化时同步刷新右侧任务面板与 `#botV4LinePicker` 选中态（同时加固 `_botSyncPickerInPlace` 值同步）。
    - 在 `_renderBotTaskFollowupHtml()` 中为已确认任务卡（不含 `待确认` 草案）新增单行轻量 `追问` 按钮（`.bot-task-followup-reply`，窄屏自动收为图标按钮），点击通过 `setBotQuickFollowupTarget()` 在输入框上方呈现 `.bot-followup-target-chip` 定向追问胶囊（支持 `×` 或 `Esc` 取消，并保留已输入草稿）。
  - `static/app.js`：
    - 新增 `dispatchBotQuickFollowup()` 并在 `#agentForm` 提交入口优先拦截已锁定的 `botState.followupTaskId`（完全跳过智能路由与项目预判）：若目标任务处于 `running`/`publishing`/`queued` 则调用 `/api/task/queue/add` 排入下一轮队列，否则调用 `/api/task/followup` 直接发起新一轮追问，并内置 409 状态竞态双向回退与跨线附件同步，最终通过 `/api/bot/thread/record-task` 将定向追问记录回写当前 Bot 对话流。
  - `workbench/bot_hub.py` & `workbench/server.py`：
    - `/api/bot/thread/record-task` 与 `record_task_in_bot_thread()` 向后兼容新增可选 `followup_info`，在对话流内生成清晰的定向追问 / 排入下一轮队列确认文案与任务状态卡。
  - `static/app.css`：
    - 补齐 `.bot-task-followup-reply`、`.bot-task-followup.is-followup-target` 与 `.bot-followup-target-chip` 深/浅色与 `<=760px` 窄屏样式（严格 CSP，零内联样式，统一语义 Token）。
- **验证结果**：
  - 离线/合成回归：`PYTHONPATH=. python3 -m unittest tests/test_bot_hub.py`（10/10）、`PYTHONPATH=. python3 tests/verify_bot_task_followup_ui.py`、`PYTHONPATH=. python3 tests/verify_bot_group_ui.py`、`bash scripts/verify.sh --ci` 全部通过；深色 Codex、浅色与 `390×844` 移动端真图核验对齐、单行高度、截断与对比度均符合规范。
  - 常驻服务生效：改动涉及 Python 后端与前端静态资源，已按 `VEECO-OPS-004` 安排脱离父进程的延迟重启脚本刷新 `local.apliot.server`。
