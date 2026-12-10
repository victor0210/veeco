# 2026-12-10 · 有新交付时顶部常驻固定绿色灯光且不展示已完成任务详情

- **适用版本 / 分支**：`v0.1.x` · `dev/pc`
- **涉及模块**：`static/app.js`、`static/views.js`、`static/app.css`、`tests/verify_in_app_task_island_ui.py`

## 问题背景

1. **绿色灯光一闪而逝**：此前新交付到达时仅在 `triggerTaskIslandFlash()` 的短暂闪烁期内把顶栏底光切为绿色，约 1.8~4 秒后即自动退回默认宠物/蓝灰灯光，用户稍不留神就看不出当前仍有未读交付。
2. **顶栏胶囊冗余展示已完成任务详情**：此前 `tone === 'ok'` 闪烁态会把完成任务标题、`已完成` 与 `查看` 塞进顶栏胶囊并接管点击直跳，挤占顶栏视觉且干扰用户自行点开动态中心浏览的习惯。

## 关键改动

1. **新交付触发不再展示已完成任务详情（`static/app.js` + `static/views.js`）**：
   - `triggerTaskIslandFlash()` 在 `tone === 'ok'` 时不写入具体任务标题与 `taskId`（`showDetails: false`），点击顶栏胶囊统一清理流光并打开 `#apTaskIslandPopover` 任务动态中心由用户自行查看（保留 `warn` 需人工拍板/回答类提醒的直达行为）；
   - `_renderTaskIslandTriggerHtml()` 仅当 `flash.tone === 'warn' && flash.showDetails !== false` 时渲染 `.tb-island-flash-wrap` 详情条，新交付态始终保持简洁计数芯片（如 `2 新交付`）+ 单次 GPU 翡翠流光扫过。
2. **未读新交付期间顶部固定常驻绿色灯光（`static/views.js` + `static/app.css`）**：
   - `renderAppTitlebar()` 新增 `hasUnreadDelivery` / `deliveryGlow`（`reviewCount > 0 && !flashWarn`），为 `#appTitlebar` 同步维护 `is-island-delivery` 类名，并将未读交付态的 `islandTone` 固定为 `ok`（`.tb-island-cluster.is-tone-ok` / `#tbIslandCenter.is-tone-ok`），同时在触发胶囊上附加 `is-has-delivery` 细翠绿描边；
   - `static/app.css` 为亮色、暗色及 Codex 深色表面分别补齐 Bot 融合态（`.app-titlebar.has-bot-cluster.is-island-delivery .tb-main-slot > .tb-crumb::before`、`.tb-island-cluster.is-tone-ok`）与非 Bot 页居中胶囊（`.tb-island-center.is-tone-ok::before`）的固定翡翠绿（`#10B981`）底光规则；
   - 闪烁计时结束后只要仍有未读新交付，绿色灯光持续常驻，直至所有未读交付被打开查看或标为已读后才自然恢复默认灯光。

## 验证证据

- **离线 / 自动化回归与视觉复核（Playwright + Chromium）**：
  - `PYTHONPATH=. python3 tests/verify_in_app_task_island_ui.py`：通过（新增断言：未读新交付常驻 `#10B981` 绿光、新交付 T3 流光不渲染 `.tb-island-flash-wrap`/标题/`已完成`/`查看` 且点击打开弹层、流光结束后仍保持常驻绿光、全部已读后恢复默认灯光，同步复核暗色/亮色/Codex/960px/390×844 及 10/14 条密集交付弹层真图）；
  - `PYTHONPATH=. python3 tests/verify_bot_header_stability_ui.py`：通过（`0.0px` 抖动）；
  - `PYTHONPATH=. python3 tests/verify_bot_mascot_work_motion_and_no_flash_ui.py`：通过；
  - `bash scripts/verify.sh --ci`：Hygiene / 静态白名单 / 版本同步 / Skill 完整性、91 个 Python 语法、39 个前端/Electron/扩展 JS/MJS 语法、全部 Node 单测全绿；Python 单测 578/579 通过（仅 `tests/test_bot_rail_search.py::test_cross_bucket_search_snippets_and_ranking` 为本改动无关的既有失败）。
- **真机 / 常驻服务实测**：
  - 本机 `http://127.0.0.1:8765/health` 在线，静态资源（`/app.js`、`/views.js`、`/app.css`）已实测直出包含 `is-island-delivery` 与 `showDetails:isWarn` 最新逻辑，刷新页面即时生效。
