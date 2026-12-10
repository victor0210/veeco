# 2026-12-09 · 应用内顶栏居中灵动岛（方案 A）与 T3 零弹窗静默流光

- **适用版本 / 分支**：`v0.1.x` · `dev/pc`
- **涉及模块**：`static/views.js`、`static/app.js`、`static/app.css`、`static/bot.js`、`static/browser_live.js`、`tests/verify_in_app_task_island_ui.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 顶栏正中双形态融合（方案 A） | Bot 页有活跃/未读交付时将 Bot 胶囊与任务动态触发器融合为统一分体胶囊（`.tb-island-cluster`），全部已读且无运行任务时自动收拢回纯 Bot 标题胶囊；非 Bot 页在 `#tbIslandCenter` 居中呈现独立胶囊（`.tb-island-pill`），全站心智与顶部物理灵动岛一致。 |
| T3 零弹窗胶囊内静默流光 | 后台任务完成或进入待拍板态时，不弹遮挡正文的悬浮层，仅在顶栏居中胶囊内短暂横向展开约 3.8s 滚播标题 + 柔光描边与单次扫光，点击直达对应任务会话并自动标已读；结束后稳态保留未读交付计数，离开回来也能一眼识别新完成项。 |
| 复用单源后端真源与已读同步 | 与顶部物理灵动岛共享 `/api/state`（`tasks` / `candidates` / `pending_workflow_gates` / `notch_seen` / `notch_pet`）、`/api/notch/status`（展开态实时活动文案水合）、`/api/task/ack` 与 `/api/notch/seen`，单条标已读、点击跳转与「全部已读」均持久化落库并同步通知物理灵动岛刷新。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| Bot 页融合胶囊垂直偏底 | `static/app.css` 中 `#workspace:has(.bot-v4-shell) .is-bot-main-slot .tb-crumb:has(.bot-tb-pill)` 使用后代匹配误命中 `.tb-island-cluster` 内的 `.bot-tb-pill`，导致 `align-items: flex-end` 覆盖居中对齐。改为直系子代 `:has(> .bot-tb-pill)`，并在 `tests/verify_in_app_task_island_ui.py` 中增加垂直居中 `<= 1.5px` 断言。 |
| 连续多任务完成时扫光动效不重放 | 同名 CSS `@keyframes` 在 `.is-flashing` 持续挂载期间不会重播。通过单调递增 `_taskIslandFlashSeq` 在 `.is-shimmer-a` / `.is-shimmer-b` 间交替切换等价关键帧（`tiShimmerSweepA` / `tiShimmerSweepB`），严格遵循 CSP（零内联样式）且无需强制回流。 |
| 窄桌面窗面包屑与居中胶囊潜在重叠 | `_updateBotTitlebarBounds` 原先对 `--island-crumb-max-w` 设 `Math.max(64, ...)` 下限；改为 `Math.max(0, ...)` 后在 960px 窄宽双侧栏下零重叠；同时调整 `refresh()` 顺序先写 `data = next` 再调用 `trackInAppIslandTransitions`，避免过渡态读到旧快照。 |
| 浅色主题 + Codex 皮肤组合下胶囊与弹层对比度失配 | `html[data-theme="light"]` 下 `#workspace:has(.session-shell.skin-codex)` 未覆写 `--ink*` 与语义色 Token，且挂载至 `document.body` 的 `#apTaskIslandPopover` 不继承 `#workspace` 暗色表面。在暗色/Codex 胶囊规则内显式声明中性暗色 Token 并移除重复 `background` 声明（恢复 `:hover` / `.is-open` 抬升态），同时为 `#apTaskIslandPopover.is-dark` 声明 `#252525` 弹层表面与暗色 Token，并在 `tests/verify_in_app_task_island_ui.py` 增加计算色值断言。 |

## 验证证据

- **离线 / 自动化回归**：
  - `PYTHONPATH=. python3 tests/verify_in_app_task_island_ui.py`（暗色 / 浅色 / 960px 窄桌 / 390×844 移动端，零控制台与页面报错，居中几何误差 `<= 1.5px`，真图复核通过）
  - `bash scripts/verify.sh --ci`（全仓语法、白名单、CSP 与单元测试）
- **常驻服务核验**：本机 `http://127.0.0.1:8765` 直接实时提供更新后的 `static/app.css` / `static/views.js` / `static/app.js` 静态资源（`/health` 返回 `ok: true`），桌面端或浏览器刷新即生效。
