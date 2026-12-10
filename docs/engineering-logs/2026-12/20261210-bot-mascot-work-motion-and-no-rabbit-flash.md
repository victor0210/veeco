# 2026-12-10 · 顶栏与思考态小动物差异化干活动画 + 刷新零兔子闪现修复

- **适用版本 / 分支**：`v0.1.x` · `dev/pc`
- **涉及模块**：`workbench/bot_group.py`、`workbench/bot_hub.py`、`static/bot.js`、`static/views.js`、`static/app.css`、`tests/test_bot_group.py`、`tests/verify_in_app_task_island_ui.py`、`tests/verify_bot_mascot_work_motion_and_no_flash_ui.py`

## 问题背景

1. **刷新页面必先闪现默认立耳兔**：`/api/state` 此前不包含 Bot 成员名册，`botView()` 首次渲染时 `botState.workspace.bot_group.members` 尚为空，`_getBotGroupMembers()` 直接回落到硬编码默认项（`Veeco Bot` + `closeup-rabbit`），直到异步 `/api/bot/workspace` 返回后才切换为用户自定义头像（如 `Vixi` / `closeup-calico`）。
2. **干活态小动物动效单一**：顶栏探头小动物（`.bot-tb-pill-svg`）在空闲、聊天思考、执行不同类型后台任务与新交付完成时表现完全一致，无状态区分；对话内思考行（`.bot-thinking-row`）在看截图、传附件、派工、追问、回复等阶段也共用同一套 `bot-mascot-think-hop`。

## 关键改动

1. **双层首帧水合彻底消除刷新闪现默认兔子**：
   - **后端直出权威名册（`workbench/bot_group.py` + `workbench/bot_hub.py`）**：新增只读轻量查询 `bot_group.list_roster_summary(db)`（走 `idx_bot_group_members_active` 索引，零写锁、结果确定不破坏 `/api/state` ETag），并挂载为 `bot_hub.snapshot_summary(db)["members"]`，使首屏 `/api/state` 返回时即具备真实配置的 Bot 名称、头像与配色。
   - **前端持久化缓存与无缝补丁（`static/bot.js` + `static/views.js`）**：增加 `veeco.botGroupRoster.v1` `localStorage` 名册缓存，`_getBotGroupMembers()` 按「实时工作台 > `/api/state` 权威名册 > 本地首帧缓存 > 仅全新空库回退默认」顺序解析；同时在 `static/views.js` 的 `_patchSidebarElInPlace()` 为 `.bot-closeup-avatar` 补齐同形同色节点复用，避免顶栏局部刷新时重播 `-motion.webp`。
2. **按干活类型与阶段差异化的小动物动效体系（`static/bot.js` + `static/views.js` + `static/app.css`）**：
   - **顶栏探头小动物 8 种状态编排（`data-bot-work-mode`）**：`_resolveBotWorkMotionState()` 依据当前思考阶段、T3 新交付流光与运行中任务语义类型实时解析工作模式，锚定底边 `transform-origin: 50% 94%` 并在安全位移范围内演出（不裁切耳朵、不脱离底边、仅 GPU `transform`/`opacity`）：
     - `code`（编码/工具）：专注节奏敲键轻点 + 节拍微火花（`bot-tb-work-code`）；
     - `search`（调研/排查/阅读/看图）：探头左右张望扫描 + 扫描微光（`bot-tb-work-search`）；
     - `browser`（页面/视觉/附件同步）：轻快巡航摆动（`bot-tb-work-browser`）；
     - `verify`（验收/修订/追问）：认真双点头核对（`bot-tb-work-verify`）；
     - `think`（规划/汇总/回复）：歪头思索浮沉 + 上升小思绪点（`bot-tb-work-think`）；
     - `dispatch`（派工/3+ 并行任务）：干劲双跳冲刺（`bot-tb-work-dispatch`）；
     - `celebrate`（新交付 T3 流光）：开心蹦跳庆祝（`bot-tb-work-celebrate`）；
     - `attention`（仅待处理无运行任务）：长周期低频探头轻提醒（`bot-tb-work-attention`）；
     - `idle`（空闲）：零 CSS 关键帧动画。
   - **多任务并发轮播**：同时运行多类任务时每 `12s` 在活跃工种模式间轻量切换 `data-bot-work-mode`（直接改属性、不触发整页重绘、不重建 `<picture>` 节点）；窗口失焦（`html.is-win-unfocused`）自动暂停、`prefers-reduced-motion: reduce` 自动静默。
   - **对话思考行按阶段差异化**：`.bot-chat-msg.is-thinking` 为 `route_vision`、`upload`、`dispatch`/`record`、`followup` 分别提供独立的关键帧与同步影子（`bot-mascot-think-hop-*` / `bot-mascot-think-shadow-*`）。

## 验证证据

- **离线 / 自动化回归**：
  - `PYTHONPATH=. python3 -m unittest tests/test_bot_group.py -v`：10/10 通过（含新增 `/api/state` `bot.members` 实时同步断言）；
  - `PYTHONPATH=. python3 tests/verify_bot_mascot_work_motion_and_no_flash_ui.py`：通过（冷启动无 `localStorage` + 热刷新两种场景在 `/api/bot/workspace` 人为延迟 `850ms` 下 `MutationObserver` 全程 `sawRabbit === false`；5 种任务工种、多任务轮播、`celebrate`、5 种思考阶段动画均差异化生效且 `<picture>` 节点零重建；失焦暂停、`prefers-reduced-motion` 关闭，暗/亮/`390×844` 真图复核无裁切无溢出）；
  - `PYTHONPATH=. python3 tests/verify_bot_thinking_animation_ui.py`：通过；
  - `PYTHONPATH=. python3 tests/verify_bot_header_stability_ui.py`：通过（`0.0px` 标题栏与悬停偏移）；
  - `PYTHONPATH=. python3 tests/verify_in_app_task_island_ui.py`：通过（保持非小动物标题栏元素零常驻动画守卫 + 校验小动物工作态动效）；
  - `bash scripts/verify.sh --ci`：Hygiene / CSP / 静态白名单 / 91 Python + 39 JS 语法 / 全部 Node 单测通过；Python 单测 576/577 通过（唯一失败项 `test_bot_rail_search.py` 为 `dev/pc` 工作区既有无关回归）。
- **真机 / 常驻服务实测**：
  - 验证 `.runtime/workbench.sqlite3` 只读 `PRAGMA integrity_check` 为 `ok`；因涉及 `workbench/bot_group.py` 与 `workbench/bot_hub.py` 后端更新，按 `VEECO-OPS-004` 通过脱离父进程的后台延迟重启脚本自动重启 `local.apliot.server`，确保 `/api/state` 返回最新 `bot.members` 字段且前端刷新即刻生效。
