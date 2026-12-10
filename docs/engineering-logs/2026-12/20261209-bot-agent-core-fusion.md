# 2026-12-09 Bot 与 Agent Core 融合（Phase 1 + Phase 2）

## 背景与目标

将原本割裂的「Veeco Bot 对话/事项看板」与「Agent 会话（Agent Core 多轮原始上下文）」在 Bot 窗口内闭环融合，实现：

- **零跳出闭环**：点击 Bot 主对话里的任务胶囊直接在中央主区原地切入内嵌 Agent Core 任务详情，移除重复的 `查看事项` 跳转按钮，顶部提供 `← 返回 Bot 对话` 一键返回；左侧导航暂保留 `Agent 会话` 作为兜底入口。
- **一体流上下文**：Bot 调度信息（状态、L1/L2/L3 档位、项目归属、验收按钮）与 Agent Core 多轮 `turns[]` 原始上下文、AG-UI 实时穿插流、Plan 方案确认卡、Agent 提问卡、产物与代码变更 Diff 融为一体流，思考与工具过程默认折叠（`details.a2ui-worked-fold`）并支持原地展开。
- **直连 Agent Core 与同步**：内嵌任务详情底部输入框直连当前 Agent Core 会话（续聊 `/api/task/followup`、插话/补充 `/api/task/action`、`/queue` 排队），提交与交互全程留在 Bot 原地；续聊完成仅原地刷新 Bot 主对话胶囊状态与轮次数，仅在进入 `blocked` / `agent_question` / `plan_confirm` 时向原 Bot 线程幂等补发一条提醒。
- **双右栏自动让位**：在 Bot 视图打开右侧上下文/Diff Review/内置浏览器/文件预览面板（`#contextSidePanel`）时自动暂收右侧任务看板（`#botTaskPanel`），关闭后自动恢复；主动展开任务看板时自动收起 `#contextSidePanel`。
- **Phase 2 多任务 DAG 与项目目录交互**：
  - 多任务 DAG 详情页默认底部输入框直连当前聚焦节点 Agent Core，内嵌节点胶囊点 `×` 切换为「整条事项全局调度（Bot）」，点节点或「切回直连」恢复。
  - 右侧任务看板在「全部工作线」视角下每条任务行末尾展示弱化项目短标签（`.bot-row-proj`），筛选单项目时自动隐藏。
  - 在右侧看板切换单项目时，联动为 Bot 主对话输入框的柔和默认偏好（顶部轻提示 `默认项目：<项目> ×`），点 `×` 可取消偏好恢复自动路由而不影响看板筛选。

## 关键实现与踩坑记录

1. **共享渲染内核避免漂移**：将 `static/agent.js` 的 `sessionView()` 核心多轮渲染抽为 `renderTaskCoreConversation(live, detail, opts)`，同时服务旧 `sessionView` 与 Bot 内嵌单体/DAG 节点详情，并复用 `#sessionScroll`、`#sessionLiveDraft`、`#sessionFollowupForm`、`#officeComposerForm` 原生事件与 SSE 流能力。
2. **双右栏自动让位状态时序坑**：`setCtxPanelOpen(true)` 会先写入 `localStorage` 再调用 `handleBotRightPanelAutoYield(true)`，若让位钩子直接依赖 `_isBotRightPanelOpen()`（其默认态会读 `isCtxPanelOpen()`）会导致误判面板原本已收起。改为基于 `#botTaskPanel` 当前 DOM 折叠态与 `rightPanelOpen` 显式值判定，修复后 E2E 与真图验证均稳定通过。
3. **DAG 节点胶囊排序冲突**：复用的 `.bot-inline-node-pill` 原带 `order: 2`（服务于 pill 输入框行内布局），在 `.bot-dag-target-bar` 中会导致胶囊跑到说明文案右侧；在 `.bot-dag-target-bar .bot-inline-node-pill` 中显式重置 `order: 0` 并放宽移动端宽度，视觉复核达标。
4. **移动端 2px 对齐误差与柔和默认项目让权**：
   - `static/app.css` 移动端（`<=768px`）`.session-composer.is-bot-embedded` 原为 `12px` 左右留白，与 `.session-scroll` 的 `14px` 存在 `2px` 偏差；统一为 `14px` 后移动端内容区与输入区达成 `0px` 对齐。
   - `static/app.js` 修正柔和默认项目偏好（`hasSoftLinePref`）：未显式点名其他项目时默认落入右侧看板所选项目且不弹窗打扰；当用户输入明确提到其他项目（`inferredFromText !== botState.line`）时主动让权给文本路由，真正做到「柔和默认偏好」而非子 Bot 硬锁。
   - `static/agent.js` 针对 Bot 内嵌移动端输入框提供语义化占位文案，避免显示本机局域网 IP 终端提示。

## 验证结果

- `python3 -m unittest tests/test_bot_hub.py -k test_embedded_core_attention_notify_and_followup_matter_sync -v`：通过（验证正常完成不刷屏、异常/提问/方案确认幂等补提醒、多轮续聊自动唤醒归档事项至 `tracking/running`）。
- `bash scripts/verify.sh --ci`：543 项 Python 单元测试 + 19 项前端单测 + 全量 JS/Python 语法、CSP、零裸 `<select>`、白名单同步检查全部通过。
- Bot 全套 Playwright E2E 与视觉真图校验通过：`verify_bot_core_fusion_ui.py`、`verify_bot_task_followup_ui.py`、`verify_bot_single_task_live_ui.py`、`verify_bot_matter_parity_ui.py`、`verify_bot_ui.py`、`verify_bot_collab_dag_ui.py`、`verify_bot_panel_ux_ui.py`、`verify_bot_group_ui.py`、`verify_bot_completed_verify_ui.py`、`verify_bot_pill_multiline_ui.py`、`verify_bot_route_choice_ui.py`、`verify_color_system_parity_ui.py`；暗色/Codex、浅色与 `390×844` 移动端真图核验对齐误差 `<= 1.5px`、零横向溢出、零裸 `<select>`。
