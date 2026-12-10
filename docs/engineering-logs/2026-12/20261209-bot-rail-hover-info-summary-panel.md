# 2026-12-09 · 左侧 Bot 头像悬浮升级为「基础信息 + 总结信息」面板并修复悬浮自动消失

- **问题定位**：
  1. 左侧 Bot Group 窄栏（`.bot-group-rail`）头像原先仅使用单行 `#apTooltip`（`Veeco Bot · 推进中 · 6 — 汇总各工作线与子 Bot 最新...`），既把默认静态文案截断成无意义省略号，也无法展示 Bot 职责、事项计数与真实最新进展；
  2. 悬浮后几秒内自动消失的直接根因有 3 处：
     - `static/views.js` 的 `render()` 入口每次都无条件调用 `hideApTooltip()`，后台轮询（`quietPoll`）与 SSE 刷新每隔数秒触发一次重绘就会把正在悬停的提示直接清掉；
     - `document.addEventListener('scroll', ..., true)` 在捕获阶段监听全页面滚动，右侧事项列表或中间对话流自动滚动时会误关闭左侧窄栏的悬浮提示；
     - 旧提示为 `pointer-events: none` 且 `pointerout` 立即隐藏，鼠标无法移入面板阅读或操作。
- **核心改动**：
  - `workbench/bot_group.py`：在 `_hydrate_member` 中增量补充向后兼容字段 `matter_stats`、`last_active_at` 与 `summary_panel`（动态生成 `headline` + 最多 3 条高信号 `highlights`，按工作线强隔离，聚合实时待处理/急件/阻塞/推进中事项、P0 私有记忆、P1 共享记忆与最近对话片段，不再回退显示无意义的默认模板文案）。
  - `static/bot.js`：移除 `.bot-avatar-btn` 的旧单行 `data-tip`，新增结构化悬浮面板 `#apBotHoverCard`（上半区「基础信息」：头像、名称、身份标签、工作线与职责、实时状态胶囊及待处理/推进中/记忆 3 项指标；下半区「进展总结」：更新时间、语义化核心摘要与对齐标签的最新要点；底栏：共享同步策略与轻量 `切换会话` / `编辑样式` 操作），并实现 `syncBotHoverCardOnRender()` 原位刷新、`220ms` 悬停桥接防抖、桥接切换时 `pointerInTrigger`/`pointerInCard` 互斥同步（避免移入面板后再移出卡住不关）、子元素 `pointerover` 不重置展示定时器，以及 `isBotHoverCardPointerActive()` 指针活跃态查询。
  - `static/views.js`：`render()` 在 `quietPoll`/`syncSidebarOnly` 及 Bot 页重绘后改为经 `reconcileApTooltipsAfterRender()` 按实际悬停/聚焦态对齐而非无条件关闭；捕获阶段 `scroll` 监听器改为仅在滚动容器包含对应触发器时才关闭对应提示；`focusout` 在指针正位于左侧 Bot 头像或 `#apBotHoverCard` 时忽略无关控件失焦。
  - `static/app.css`：新增 `.ap-bot-hover-card` 亮/暗/Codex 双主题样式（含左侧 `26px` 全覆盖透明悬停桥接伪元素、对齐标签栏、严格 CSP 零内联样式及 `<= 760px` / 触屏自动隐藏）。
  - `tests/test_bot_group.py`、`tests/verify_bot_panel_ux_ui.py`：补齐后端 `summary_panel` 隔离与动态摘要单测，更新 Playwright E2E 验证基础信息/总结信息结构、后台 `render({quietPoll:true})`/`render()` + 无关滚动 + 无关控件失焦不消失、跨间隙桥接慢移与移入面板保持开启、移出后正常关闭，以及亮/暗主题真图复核。
- **验证结果**：
  - `python3 -m unittest tests/test_bot_group.py -v`（10/10 通过）；
  - `python3 tests/verify_bot_panel_ux_ui.py` 与 `PYTHONPATH=. python3 tests/verify_bot_group_ui.py` 全部通过，亮/暗主题真图复核无遮挡、无截断错位、无控制台报错；
  - `bash scripts/verify.sh --ci` 静态卫生、白名单一致性、91 Python + 39 JS/MJS 语法、全部 Node 单测与 524/526 Python 单测通过（仅 `tests/test_relay_tunnel.py` 存在与本次改动无关的 2 项既有失败），已通过脱离父进程的后台延迟 `launchctl kickstart -k gui/$(id -u)/local.apliot.server` 平滑重启本地服务使 Python 后端新字段生效。
